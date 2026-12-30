"""仅本机临时项目。按原号分别留错、复验，所有命令均另启进程。"""
import json
import unittest
import test_lifecycle as fixture


class Facts(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit

    def start(self, n, source, goal=None):
        sid = "S-%03d" % n
        self.assertEqual(self.cli("start", "--work", "research", "--goal", goal or "本地统计第%d组" % n,
                                  "--source", source, "--depends", source, "--builder", "reviewer",
                                  "--accept", "按原表计算", "--counterexample", "不能遗漏")["id"], sid)
        return sid

    def save(self, sid, name, fact, outcome="passed", fail=None, entry="核算", item="R1"):
        path = self.root / "Dashboard/Artifacts" / ("Goal-" + sid) / (name + ".json")
        if not path.exists():
            path.write_text(json.dumps(dict(result=name, sge_fact_v1=fact), ensure_ascii=False))
        return self.cli("record", "--id", sid, "--item", item, "--entry", entry, "--input", "同一原表按核实版本",
                        "--observed", name, "--outcome", outcome, "--evidence", path.name, "--before", "初始统计",
                        *(["--fact"] if fact else []), fail=fail)

    def read(self, sid):
        return self.cli("resume", "--id", sid)

    def test_rounds(self):
        a,b,c,d = [self.start(i,s) for i,s in enumerate(["检测台账","检测台账","两份统计","座椅台账"],1)]
        old = dict(field="CAB/41/date",version="2日",basis="12月原表")
        ra = self.save(a,"a1",old)["head"]
        rb = self.save(b,"b1",old)["head"]
        use = dict(uses={a+"/R1":ra,b+"/R1":rb},basis="核对两份统计原件")
        self.save(c,"c1",use)
        self.save(d,"d1",dict(old,field="SEAT/41/units"))
        self.cli("gate","--id",b,"--phase","acceptance")
        change = dict(old,change=dict(prior=ra,to="3日"),basis="更正原表第41项")
        first = self.save(a,"更正",change,"failed")
        stamp = first["head"]
        self.assertEqual(set(first["fact_review"]["items"]),{a+"/R1"})
        self.assertEqual(self.save(a,"更正",change,"failed")["head"],stamp)
        self.assertTrue(self.read(c)["boundary"]["can_finish"])
        self.assertEqual(self.read(c)["fact_review"]["items"][c+"/R1"]["executor_references"],use["uses"])
        self.cli("gate","--id",b,"--phase","acceptance")
        for key in (b,c,d):
            self.cli("finish","--id",key)
        self.cli("check",fail="unresolved_failures")
        action = dict(old,version="3日",retests=[stamp])
        self.save(a,"a1",action,fail="fact_evidence_reuse")
        self.save(a,"a2",action)
        self.cli("finish","--id",a)

    def test_missing_and_unmarked(self):
        a = self.start(1,"表格")
        e = self.save(a,"普通",None)
        self.assertNotIn("fact_review", e)
        self.save(a,"再核",None,"failed")
        self.assertNotIn("fact_review",self.read(a))
        b = self.start(2,"用上游")
        r = self.save(b,"缺边",dict(uses={"S-003/R1":None},basis="来源不全"))
        self.assertEqual(r["fact_review"]["items"][b+"/R1"]["executor_references"],{"S-003/R1":None})
        c = self.start(3,"循环对照")
        self.save(c,"循环",dict(uses={"S-002/R1":None},basis="依赖待核"))
        self.assertEqual(set(self.read(b)["fact_review"]["items"]),{b+"/R1"})

    def test_repeated_failures_and_conflict(self):
        a = self.start(1,"来源甲")
        old = dict(field="具体记录/字段",version="v1",basis="原件第一版")
        head = self.save(a,"首版",old)["head"]
        v2 = dict(old,change=dict(prior=head,to="v2"),basis="第二版")
        first = self.save(a,"错一",v2,"failed")["head"]
        next_change = dict(old,version="v2",change=dict(prior=first,to="v3"),basis="第三版")
        second = self.save(a,"错二",next_change,"blocked")["head"]
        self.save(a,"漏验",dict(old,version="v3",retests=[second]),fail="fact_recheck_required")
        self.save(a,"已复验",dict(old,version="v3",retests=[first,second]))
        conflict = dict(old,change=dict(prior=head,to="分叉"),basis="冲突依据")
        self.save(a,"分叉版本",conflict,"failed")
        self.assertEqual(self.read(a)["fact_review"]["items"][a+"/R1"]["status"],"unknown")

    def test_same_source_other_column_and_final(self):
        a = self.start(1,"登记表")
        d = self.start(2,"登记表")
        b = self.start(3,"登记表")
        old = dict(field="第六列",version="原表",basis="表版本1")
        head = self.save(a,"无标记旧证",None)["head"]
        self.save(d,"其他列",dict(old,field="第十列"))
        self.save(b,"沿用",old)
        self.cli("finish","--id",b)
        batch = self.root / "Dashboard/Artifacts" / ("Goal-" + b)
        final = (batch / "completion.json").read_bytes()
        changed = self.save(a,"更正",dict(old,change=dict(prior=head,to="校正表")),"failed")
        self.assertNotIn(d+"/R1",changed["fact_review"]["items"])
        self.assertTrue(self.read(b)["fact_review"]["items"][b+"/R1"]["archived"])
        self.assertEqual((batch / "completion.json").read_bytes(),final)

    def test_unmarked_retry(self):
        a = self.start(1,"旧台账")
        head = self.save(a,"普通原件",None)["head"]
        change = dict(field="41/日期",version="2日",basis="核过原件",change=dict(prior=head,to="3日"))
        once = self.save(a,"已核勘误",change,"failed")
        again = self.save(a,"已核勘误",change,"failed")
        self.assertEqual(again["status"],"unchanged")
        self.assertEqual(again["head"],once["head"])
        self.assertEqual(again["fact_review"],once["fact_review"])
        self.save(a,"错引旧版",dict(change,version="1日"),"failed",fail="fact_prior_mismatch")
        self.save(a,"复验",dict(field="41/日期",version="3日",basis="新原件",retests=[once["head"]]))
        self.cli("finish","--id",a)

    def duplicate(self, first, other_basis="核实同一原件", other_version="v2"):
        a, b, c = [self.start(i, "同一台账" if i < 3 else "两组结果") for i in (1, 2, 3)]
        old = dict(field="CAB/41/date", version="v1", basis="初版台账")
        original = {k: self.save(k, "初版", old)["head"] for k in (a, b)}
        used = dict(basis="联合复核", uses={k+"/R1": original[k] for k in (a, b)})
        self.save(c, "联合原件", used)
        second = b if first == a else a

        def correct(k, basis, version):
            change = dict(old, basis=basis, change=dict(prior=original[k], to=version))
            return self.save(k, "勘误", change, "failed")["head"]

        first_id = correct(first, "核实同一原件", "v2")
        error = self.save(c, "受阻", dict(used, respond=[first_id]), "blocked")["head"]
        second_id = correct(second, other_basis, other_version)
        items = self.read(c)["fact_review"]["items"]
        self.assertEqual(set(items),{c+"/R1"})
        self.assertEqual(items[c+"/R1"]["executor_references"],used["uses"])
        return old, used, error, {first: first_id, second: second_id}

    def recheck_duplicate(self, first, **options):
        old, used, error, ids = self.duplicate(first, **options)
        c = "S-003"
        self.cli("finish","--id",c,fail="unresolved_requirements")
        self.save(c,"错误样本",dict(used,retests=[error]),entry="不同入口",fail="fact_case_changed")
        self.save(c,"汇总复验",dict(used,retests=[error]))
        self.cli("finish","--id",c)
        for sid in ids:
            self.assertTrue(self.read(sid)["pending"])

    def test_higher_number_first(self):
        self.recheck_duplicate("S-002")

    def test_lower_number_first(self):
        self.recheck_duplicate("S-001")

    def test_different_basis(self):
        self.recheck_duplicate("S-002",other_basis="另一份依据")

    def test_competing_versions(self):
        self.recheck_duplicate("S-001",other_version="v3")

    def test_missing_duplicate_evidence(self):
        self.duplicate("S-002")
        p = self.root / "Dashboard/Artifacts/Goal-S-002/勘误.json"
        p.rename(self.folder / "missing.json")
        self.assertTrue(self.read("S-003")["pending"])
        self.cli("resume","--id","S-002",fail="勘误.json")
