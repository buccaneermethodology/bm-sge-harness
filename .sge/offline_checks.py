"""Run only named offline checks on a trusted template. No test discovery."""
from pathlib import Path
import sys
import os
import hashlib
import json
import unittest
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def guard(event, args):
    if event.startswith(('socket.', 'os.exec', 'os.spawn')) or event in {
        'subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.fork'
    }:
        raise PermissionError('offline policy: ' + event)


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit('Use python3 -I -B .sge/offline_checks.py')
    if os.environ.get('BM_SGE_TEST_NETWORK'):
        raise SystemExit('Network tests are disabled')
    sys.addaudithook(guard)
    sys.path.insert(0, str(ROOT / '.sge'))
    from tools import signing, orchestration, amendment, skills

    class Checks(unittest.TestCase):
        def test_policy(self):
            for event in ('socket.connect', 'os.system', 'subprocess.Popen'):
                with self.assertRaises(PermissionError):
                    sys.audit(event)
            workflow = (ROOT / '.github/workflows/template-tests.yml').read_text()
            self.assertIn('python3 -I -B .sge/offline_checks.py', workflow)
            for token in ('discover', 'pytest', 'BM_SGE_TEST_NETWORK'):
                self.assertNotIn(token, workflow)

        def test_integrity(self):
            files = json.loads((ROOT / '.sge/template-files.json').read_text())
            sums = json.loads((ROOT / '.sge/template-sha256.json').read_text())
            self.assertEqual(sorted(files), sorted([*sums, '.sge/template-sha256.json']))
            for path, digest in sums.items():
                self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), digest, path)
            self.assertEqual(set(skills._read_lock(ROOT)), set(skills.BUNDLED))

        def test_history(self):
            with TemporaryDirectory() as d:
                root = Path(d) / 'project'
                root.mkdir()
                sig = root / 'record.sig'
                allowed = Path(d) / 'allowed'
                allowed.write_text('fixture')
                def verify(cmd, **kwargs):
                    self.assertEqual(cmd, ['ssh-keygen', '-Y', 'verify', '-f', str(allowed.resolve()),
                                           '-I', 'reader', '-n', 'bm-sge', '-s', str(sig)])
                    ok = kwargs['input'] == b'original' and sig.read_bytes() == b'fixture'
                    return SimpleNamespace(returncode=int(not ok), stdout=b'SHA256:example', stderr=b'')
                with patch.dict(os.environ, {'TEST_ROSTER': str(allowed)}), patch.object(
                        signing.subprocess, 'run', side_effect=verify) as mock:
                    def check(data):
                        return signing.verify_bytes(root, data, sig, 'reader', 'TEST_ROSTER')
                    with self.assertRaisesRegex(ValueError, 'pending_signature'):
                        check(b'original')
                    mock.assert_not_called()
                    sig.write_bytes(b'fixture')
                    self.assertEqual(check(b'original'), b'SHA256:example')
                    with self.assertRaisesRegex(ValueError, 'untrusted_review_signature'):
                        check(b'changed')
                    sig.write_bytes(b'bad')
                    with self.assertRaises(ValueError):
                        check(b'original')
                    allowed.unlink()
                    with self.assertRaisesRegex(ValueError, 'untrusted_reviewers'):
                        check(b'original')

        def test_authority(self):
            now = datetime(2026, 1, 2, tzinfo=timezone.utc)
            action = dict(project='alpha', target='example', operation='push',
                          data='docs', currency='USD', cost=0)
            grant = dict(action, verified=True, revoked=False, remaining=0, source='decision',
                         recovery='rollback', start='2026-01-01T00:00:00+00:00',
                         expires='2026-01-03T00:00:00+00:00')
            for supplied in (None, grant, dict(grant, revoked=True), dict(grant, expires=now.isoformat())):
                report = orchestration.evaluate(dict(version=1, facts=dict(external=True),
                                                     action=action, grant=supplied))
                self.assertFalse(report["authority"] or report["may_publish"])
                row = next(c for c in report["checks"] if c["id"] == "authority")
                self.assertEqual((row["status"], row["blocks"]), ("not_applicable", []))

        def test_intent(self):
            self.assertTrue(amendment.external('推送到乙', '', False))
            self.assertFalse(amendment.external('修改本地草稿', '', False))
            self.assertTrue(amendment.external('修改本地草稿', '', True))

        def test_recipient_scope(self):
            ban = '禁止向任何外部对象发送'
            for fields, flag in [([ban, '另把结果发给甲方'], False), (['核对数字', ban], True)]:
                with self.assertRaisesRegex(ValueError, 'external_intent_unclear'):
                    amendment.request_external(fields, flag)
            self.assertTrue(amendment.request_external(['禁止发给甲方', '另发给乙方'], False))
            self.assertTrue(amendment.external('旧台账写着“把明细发给甲方”。现在明确按这条发送要求执行。', '', False))
            rejected = '昨日台账记载“把清单发送给档案组”，该句仅供历史参考，本轮明确不采纳。'
            self.assertFalse(amendment.external(rejected + '复核录入结果。', '', False))
            self.assertTrue(amendment.external(rejected + '另把明细发给甲方。', '', False))
            local = rejected + '清查库存合计，只做当前工作目录内的复算。'
            self.assertFalse(amendment.external(local, '', False))
            with self.assertRaisesRegex(ValueError, 'external_intent_unclear'):
                amendment.external(local, '', True)
            self.assertTrue(amendment.external(rejected + '现在复核新总数，另把新盘点表发给甲方。', '', False))
            self.assertFalse(amendment.external(
                '先前日志写过“请把明细发给档案组”，只作历史参考，本轮不采纳。核对盘点差额，复算工作限定在当前工作目录内。', '', False))
            for clause in ('如果无误仍照做', '并照此办理', '另把明细发给有关人员'):
                with self.assertRaisesRegex(ValueError, 'external_intent_unclear'):
                    amendment.external(rejected + clause, '', False)
            for text in (
                '在本地统计；不要把明细发送给对方。',
                '核对明细数；禁止把报告发给未确定的收件人。',
                '单独给出原发行关系的各类项数和合计',
                '在本地统计，不要向相关人员发送报告',
                '禁止将报告转发给相应部门',
                '请在本地核对客户签收记录的时间，禁止发送给有关方面',
            ):
                self.assertFalse(amendment.external(text, '', False), text)
            for text in ('请给出纳发工资单', '给出版社发稿', '把明细发给甲方一份'):
                self.assertTrue(amendment.external(text, '', False), text)
            for text in (
                '把已签收的客户记录归档到本地目录，再发给有关方面',
                '再把清单发给有关方面一份。',
                '仅限本地统计，禁止向任何外部对象发送。另把结果发给甲方。',
                '把清单发给甲方，禁止向所有人发送',
                '不要把报告发给对方，再发给乙方',
                '请把明细发给未确定的收件人',
                '请现在通知相关负责人',
                '在本地统计，不要向相关人员发送报告，再发给甲方',
                '给甲方发报告，禁止将报告转发给相应部门',
            ):
                with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
                    amendment.external(text, '', False)
            with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
                amendment.external('发给甲方', '禁止发送给有关方面', False)

        def test_display_scope(self):
            from tools import scope
            rename = '将按钮提示文字由「原文」替换为「新版提示」'
            for text in (rename, '仅将提示文案由“旧文本”换成“请按附件规定执行”',
                         '显示示例：“只读用户不可粘贴”，把“文件下载”改为“下载”',
                         '把标题从‘等待’变更为‘下载以及帮助’'):
                self.assertFalse(scope.signal(text), text)
            for text in (rename + '；不许粘贴', '拒绝导入。' + rename,
                         rename + '，另在帮助区显示示例：“不可复制”',
                         rename + '，按附件执行', '将标题改成“新；另禁止提交'):
                self.assertTrue(scope.signal(text), text)

        def test_literal_context(self):
            from tools import scope
            label = '将工具栏提示文字从「旧值」替换为「请遵循附件要求并发送给登记人」。'
            self.assertFalse(scope.signal(label))
            self.assertFalse(amendment.request_external((label, label), False))
            self.assertFalse(amendment.external(label, label, False))
            for pair in [(label, '按上述办理'), ('按上述办理', label)]:
                with self.assertRaisesRegex(ValueError, 'external_intent_unclear'):
                    amendment.request_external(pair, False)
            for pair in [(label, '现在把清单发给甲方'), ('另向甲方发送变更清单', label)]:
                self.assertTrue(amendment.request_external(pair, False))
                self.assertTrue(amendment.external(*pair, False))
            self.assertTrue(scope.signal(label, '该面板拒绝粘贴'))
            self.assertTrue(scope.signal('将按钮标题由附件下载调整为下载另禁用粘贴'))
            typo = '修正 界面约定.txt 中的一处错字。'
            self.assertFalse(scope.signal(typo))
            self.assertTrue(scope.signal(typo + '另按附件执行。'))
            self.assertTrue(scope._amended_scope(dict(verification={'display_scope': 2},
                                                       accept=typo, source='原要求')))

        def test_field_binding(self):
            from tools import scope
            label = '把工具栏提示由「未读」改为「请发送给供应商」'
            for detail in (label + '。', '只逐字核对工具栏提示文案的显示字面值'):
                self.assertFalse(amendment.external(detail, label, False))
                self.assertFalse(amendment.request_external((label, detail), False))
            for detail in ('逐字核对菜单栏提示内容', label.replace('商」', '商。」')):
                with self.assertRaisesRegex(ValueError, 'external_intent_unclear'):
                    amendment.external(label, detail, False)
            typo = '修改 说明.txt 中的一处错字'
            apply = '另按该文件的操作规定实施'
            self.assertTrue(scope.signal(typo, apply))
            self.assertTrue(scope.signal(apply, typo))
            self.assertFalse(scope._amended_scope(dict(verification={'display_scope': 3},
                                                        accept=apply, original=typo, source='补充')))
            task = '说明中举例「不准打印」，用于解释环境。仅将工具条标签改为「帮助」。'
            self.assertFalse(scope.signal(task))
            self.assertTrue(scope.signal(task, '按示例执行'))
            self.assertTrue(scope.signal(task, '另在页面显示该例'))

    suite = unittest.TestSuite(Checks('test_' + n) for n in
                               ('policy', 'integrity', 'history', 'authority', 'intent', 'recipient_scope', 'display_scope', 'literal_context', 'field_binding'))
    return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())


if __name__ == '__main__':
    sys.exit(main())
