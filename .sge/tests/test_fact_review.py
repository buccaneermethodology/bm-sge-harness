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
        self.assertEqual(set(first["fact_review"]["items"]), {x+"/R1" for x in (a,b,c)})
        self.assertEqual(self.save(a,"更正",change,"failed")["head"],stamp)
        self.assertEqual(self.read(d)["fact_review"]["waiting"],[])
        self.assertNotIn("finish",self.read(b)["next"])
        self.assertFalse(self.read(c)["boundary"]["can_finish"])
        self.cli("note","--id",b,"--owner","next-reader","--next","仅交接说明")
        action = dict(old,version="3日",retests=[stamp])
        self.save(a,"a1",action,fail="fact_evidence_reuse")
        self.save(a,"a2",action)
        # A 已无未解失败，B 旧结果通过，不能靠历史失败或原话未核先拦。
        self.cli("gate","--id",b,"--phase","acceptance",fail="fact_recheck_required")
        self.cli("finish","--id",b,fail="fact_recheck_required")
        self.cli("finish","--id",d)
        self.assertTrue(self.cli("check",fail="fact_recheck_required")["per_task"][c]["fact_review"]["waiting"])
        miss = self.save(c,"c错",dict(use,respond=[stamp]),"blocked")["head"]
        self.save(c,"c早",dict(use,retests=[miss]),fail="fact_recheck_required")
        bad = self.save(b,"b错",dict(old,respond=[stamp]),"failed")["head"]
        self.save(b,"换入口",dict(action,retests=[bad]),entry="其他",fail="fact_case_changed")
        br = self.save(b,"b2",dict(action,retests=[bad]))["head"]
        ar = self.read(a)["boundary"]["head"]
        fresh = dict(use,uses={a+"/R1":ar,b+"/R1":br},retests=[miss])
        self.save(c,"c2",fresh)
        self.cli("gate","--id",c,"--phase","acceptance")
        second = dict(old,version="3日",change=dict(prior=ar,to="4日"))
        again = self.save(a,"二次更正",second,"failed")["head"]
        self.save(a,"漏首轮",dict(old,version="4日",retests=[again]),fail="fact_recheck_required")
        self.save(a,"a3",dict(old,version="4日",retests=[stamp,again]))
        self.assertTrue(self.read(c)["fact_review"]["waiting"])
        self.assertTrue(self.read(b)["fact_review"]["waiting"])

    def test_missing_and_unmarked(self):
        a = self.start(1,"表格")
        e = self.save(a,"普通",None)
        self.assertNotIn("fact_review", e)
        self.save(a,"再核",None,"failed")
        self.assertNotIn("fact_review",self.read(a))
        b = self.start(2,"用上游")
        r = self.save(b,"缺边",dict(uses={"S-003/R1":None},basis="来源不全"))
        self.assertEqual(r["fact_review"]["items"][b+"/R1"]["status"],"unknown")
        c = self.start(3,"循环对照")
        self.save(c,"循环",dict(uses={"S-002/R1":None},basis="依赖待核"))
        self.assertIn("循环",str(self.read(b)["fact_review"]))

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
        for k in (a, b, c):
            self.assertEqual({r["event"] for r in items[k+"/R1"]["changes"]}, {first_id, second_id})
        return old, used, error, {first: first_id, second: second_id}

    def recheck_duplicate(self, first):
        old, used, error, ids = self.duplicate(first)
        c = "S-003"
        self.assertEqual(self.read(c)["fact_review"]["items"][c+"/R1"]["status"], "recheck")
        self.save(c, "不存在", dict(used, respond=["0"*64]), "failed", fail="fact_correction_mismatch")
        current = {}
        for k, event in ids.items():
            current[k+"/R1"] = self.save(k, "新证", dict(old, version="v2", retests=[event]))["head"]
        self.save(c, "旧引用", dict(used, retests=[error]), fail="fact_recheck_required")
        missing = {**current, first+"/R1": None}
        self.save(c, "不明上游", dict(used, uses=missing, retests=[error]), fail="fact_recheck_required")
        # 不补第二份回应，只用首次报告的摘要也应能复验同一次事实更正。
        final = self.save(c, "汇总复验", dict(used, uses=current, retests=[error]))
        self.assertEqual(final["fact_review"]["items"][c+"/R1"]["status"], "verified")
        self.cli("gate", "--id", c, "--phase", "acceptance")
        self.cli("finish", "--id", c)

    def test_higher_number_first(self):
        self.recheck_duplicate("S-002")

    def test_lower_number_first(self):
        self.recheck_duplicate("S-001")

    def test_different_basis(self):
        old, _, _, ids = self.duplicate("S-002", other_basis="另一份未经核实依据")
        for k in (*ids, "S-003"):
            row = self.read(k)["fact_review"]["items"][k+"/R1"]
            self.assertEqual(row["status"], "unknown")
            self.assertIn("依据不一致", row["reason"])
        for k, event in ids.items():
            self.save(k, "不可放行", dict(old, version="v2", retests=[event]), fail="fact_recheck_required")
        self.cli("finish", "--id", "S-003", fail="fact_recheck_required")

    def test_competing_versions(self):
        old, _, _, ids = self.duplicate("S-001", other_version="v3")
        for k in (*ids, "S-003"):
            row = self.read(k)["fact_review"]["items"][k+"/R1"]
            self.assertEqual(row["status"], "unknown")
            self.assertIn("版本冲突", row["reason"])
        self.save("S-001", "选一版", dict(old, version="v2", retests=[ids["S-001"]]),
                  fail="fact_recheck_required")
        self.cli("finish", "--id", "S-003", fail="fact_recheck_required")

    def test_missing_duplicate_evidence(self):
        self.duplicate("S-002")
        p = self.root / "Dashboard/Artifacts/Goal-S-002/勘误.json"
        moved = self.folder / "missing.json"
        p.rename(moved)
        try:
            for op in ("resume", "finish"):
                self.cli(op, "--id", "S-003", fail="勘误.json")
        finally:
            moved.rename(p)
        self.assertEqual(self.read("S-003")["fact_review"]["items"]["S-003/R1"]["status"], "recheck")
