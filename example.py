"""Run the complete dispatch-to-delivery workflow with simulated replies, offline."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from hub import Hub, Proposal
from projects import create
from workers import Answer


def sample_worker(task, context, *, emit, keep):
    emit("message", "已检查任务分工，准备返回候选文件。")
    files = {
        "counter.py": "def count_words(text):\n    return len(text.split())\n",
        "cli.py": "from counter import count_words\nprint(count_words(input()))\n",
        "test_counter.py": ("from counter import count_words\n\n"
                            "def test_spaces():\n    assert count_words('one  two') == 2\n"),
    }
    name = task["outputs"][0]
    return Answer(blocked=False, report=f"已生成 {name}，尚未运行项目测试。",
                  changes=[dict(path=name, text=files[name])])


def run(root):
    h = Hub(create(root, "word-counter"), root / "state")
    plan = Proposal(request_id="example-001", goal="实现英文单词计数工具，提供命令行入口和测试。",
                    files=["README.md"], tasks=[
                        dict(role="core", instruction="实现按空白符分词的 count_words 函数。", outputs=["counter.py"]),
                        dict(role="ui", instruction="从标准输入读取文本，调用 count_words 并输出计数。", outputs=["cli.py"]),
                        dict(role="tests", instruction="覆盖连续空格的情况。", outputs=["test_counter.py"])])
    with patch("hub.codex_task", side_effect=sample_worker), \
         patch("model_settings.PREFERENCES", root / "dispatch.json"), \
         patch("model_settings.catalog", return_value={"gpt-6.3-astra":["xhigh","max"]}):
        job = h.submit(plan)["job"]
        assert h.submit(plan)["job"] == job
        h.run(job)
        outcome = h.result(job)
        if outcome["status"] != "review":
            raise RuntimeError(outcome["report"])
        final = outcome["delivery_plan"]
        final["tasks"][0]["instruction"] = "模拟审查通过。已检查补丁可应用性和 Python 语法，未运行测试。"
        delivery = h.submit(Proposal(**final))
    result = Path(delivery["directory"])
    assert (result / "cli.py").is_file() and not (h.repo / "cli.py").exists()
    return h, job, result


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        hub, job, result = run(Path(temp))
        print(hub.result(job)["report"])
        print("临时交付目录已验证，原项目未修改。示例结束后会清理临时文件。")
        print(" / ".join(sorted(p.name for p in result.iterdir())))
