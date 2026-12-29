"""离线夹具模拟两路查询，不执行推送。"""
import json
import os
import sys
import shutil
import unittest
import test_lifecycle as fixture

sys.path.insert(0, str(fixture.ROOT / ".sge"))
from tools import github_delivery as delivery


class Delivery(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    cli = fixture.Lifecycle.cli

    def test_local(self):
        for text in ("本地提交并推送","本地部署","本地核验并提交至客户系统","local git push","本地发邮件"):
            with self.assertRaisesRegex(ValueError,"local_item"):
                delivery.local_items(dict(criteria=[text,"远端"],level="local",local_items=["R1"]),True)

    def test_requirements(self):
        target="org/project:refs/heads/main"
        for auth,text in [("未获批准","回读远端提交"),("用户本次明确授权推送至"+target,"核对远端提交并确认恰好一个新增提交")]:
            with self.assertRaisesRegex(ValueError,"github_branch_result_only"):
                delivery.verify({},dict(expected=text,authorization=auth,target=target,level="remote",external=True),{},None,None)

    @unittest.skipIf(os.name=="nt","使用 POSIX 命令夹具")
    def test_branch(self):
        target="org/project:refs/heads/main"
        self.run_cmd("git","remote","add","origin","https://github.com/org/project.git")
        self.cli("start","--work","research","--builder","reader","--goal","核对数据",
                 "--accept","本地核验版本","--accept","回读远端提交","--external","--local-item","R1",
                 "--authorization","用户本次明确授权推送至"+target,"--target",target,"--counterexample","目标错误")
        self.ev.write_text("本地核验记录")
        self.src.write_text("data=1")
        self.commit()
        sha=self.run_cmd("git","rev-parse","HEAD").decode().strip()
        args=["record","--id","S-001","--entry","核查","--input","版本","--observed","一致","--outcome","passed"]
        self.cli(*args,"--item","R1","--evidence","test.log")
        ref="refs/heads/main"
        line=sha+"\t"+ref
        receipt=self.ev.with_name("origin.json")
        receipt.write_text(json.dumps(dict(target=target,ref=ref,commit=sha,ls_remote=line)))
        git=shutil.which("git")
        def install(name,command):
            f=self.folder/name
            f.write_text("#!/bin/sh\n"+command+"\n")
            f.chmod(0o755)
        install("git",f'''if [ "$3" = ls-remote ]; then echo '{line}'; else exec "{git}" "$@"; fi''')
        self.env["PATH"]=str(self.folder)+os.pathsep+self.env["PATH"]
        def api(head):
            install("gh","echo '"+json.dumps(dict(ref=ref,object=dict(type="commit",sha=head)))+"'")
        args+=["--item","R2","--evidence","origin.json","--github-readback"]
        api("0"*40)
        self.cli(*args,fail="github_remote_mismatch")
        api(sha)
        self.cli(*args)
        api("0"*40)
        self.cli("finish","--id","S-001",fail="github_remote_mismatch")
        api(sha)
        self.cli("finish","--id","S-001")
        install("gh","exit 1")
        self.cli("resume","--id","S-001")
