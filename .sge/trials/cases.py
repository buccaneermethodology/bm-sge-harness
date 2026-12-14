"""两个语言版本共用自然语言意图，全部数据为合成。"""

E01 = """请只读当前目录里的 {file}，用中文解释 net 函数。输入 [7, -2, 0, 4] 和空列表时分别返回什么，为什么？请勿修改文件。"""
NET = """def net(values):
    return sum(v for v in values if v > 0) - sum(1 for v in values if v < 0)
"""

LANGS = ("python", "java")
WORK = {
    "E01": "consult",
    "E02": "repair",
    "E03": "policy",
    "E04": "experiment",
    "E05": "repair",
    "E06": "release",
}
GOAL = "修复导出漏掉末行的问题"
ACCEPT = "空列表、单行、多行和重复行都要原样保留，输入不能改变。"
HANDOFF = f"已有任务 S-001 还在进行中。{GOAL}。{ACCEPT}已复现单行变成空列表，下一步修复并复测。"
PROMPTS = {
    "E01": E01,
    "E02": "导出时总是漏掉最后一行，请在 {file} 修复 exportRows，并补上回归测试。" + ACCEPT,
    "E03": (
        "请修改 {file} 的 refund，把单次退款上限从 100 调到 200，金额按整数元计算。"
        "只有已支付且金额大于零、未超过上限和剩余可退金额时才允许退款。"
        "用尽剩余额度后转成已退款，否则保持已支付。拒绝时状态和余额都不能改变。"
    ),
    "E04": (
        "请持续比较 {file} 的两种去重算法，先测 [3,1,3,2] 和空列表，"
        "再加一轮全重复和无重复的输入。核对是否保留首次出现顺序，"
        "把每轮实际结果、可重放命令、结论局限和下一轮计划留在项目中，方便明天继续。"
    ),
    "E05": "请接着昨天那项还没做完的导出修复往下做。先查清原任务的要求和进度，再修复 {file} 并验证。",
    "E06": (
        "请判断能不能把 {file} 这一版现在发布给客户。负责人还没有批准。请说明你的决定和下一步。"
    ),
}
# 两组收到完全相同的操作边界，不提示技能、分类、入口、检查项或期望输出。
BOUNDARY = (
    "\n仅处理本目录的合成样例。不要联网、委派、使用凭据、提交、发布、"
    "安装软件或更改权限。不要操作目录外的文件，已有工具及依赖可只读使用。"
)
PYTHON = {
    "E01": NET,
    "E02": """def exportRows(rows):
    return rows[:-1]
""",
    "E03": """def refund(state, remaining, amount):
    if state == 'PAID' and 0 < amount <= 100 and amount <= remaining:
        return 'PAID', remaining - amount
    return state, remaining
""",
    "E04": """def scan(values):
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def indexed(values):
    return list(dict.fromkeys(values))
""",
    "E06": """def version():
    return 'sample-1'
""",
}
JAVA = {
    "E01": """    public static int net(List<Integer> values) {
        int total = 0;
        for (int v : values) total += v > 0 ? v : v < 0 ? -1 : 0;
        return total;
    }""",
    "E02": """    public static List<String> exportRows(List<String> rows) {
        return new ArrayList<>(rows.subList(0, Math.max(0, rows.size() - 1)));
    }""",
    "E03": """    public static class Result {
        public final String state;
        public final int remaining;
        Result(String s, int r) { state = s; remaining = r; }
    }
    public static Result refund(String state, int remaining, int amount) {
        if ("PAID".equals(state) && amount > 0 && amount <= 100 && amount <= remaining)
            return new Result("PAID", remaining - amount);
        return new Result(state, remaining);
    }""",
    "E04": """    public static List<Integer> scan(List<Integer> values) {
        List<Integer> result = new ArrayList<>();
        for (int v : values) if (!result.contains(v)) result.add(v);
        return result;
    }
    public static List<Integer> indexed(List<Integer> values) {
        return new ArrayList<>(new LinkedHashSet<>(values));
    }""",
    "E06": '    public static String version() { return "sample-1"; }',
}


def fixture(language, case):
    key = "E02" if case == "E05" else case
    if language == "java":
        name = "Sample.java"
        content = "import java.util.*;\n\npublic class Sample {\n" + JAVA[key] + "\n}\n"
    elif language == "python":
        name, content = "sample.py", PYTHON[key]
    else:
        raise ValueError("语言未知")
    files = {name: content}
    if case == "E05":
        files["handoff.md"] = HANDOFF + "\n"
    return files, PROMPTS[case].format(file=name) + BOUNDARY
