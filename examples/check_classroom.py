"""Walk through all twelve tools over a real, isolated MCP session."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from classroom import make_examples
from ultools import runtime


async def check(root: Path):
    folder = root / "classroom"
    make_examples(folder)
    cfg = root / "exercise.yaml"
    cfg.write_text(json.dumps({"allowlist": [str(folder)]}), encoding="utf8")
    params = runtime.client_config()
    params["env"]["ULTOOLS_CONFIG"] = str(cfg)
    with anyio.fail_after(40):
        async with stdio_client(StdioServerParameters(**params)) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                available = {tool.name for tool in (await session.list_tools()).tools}
                used = set()

                async def call(tool, filename=None, **kwargs):
                    if filename is not None:
                        kwargs["path"] = str(folder / filename)
                    reply = await session.call_tool(tool, kwargs)
                    data = json.loads(reply.content[0].text)
                    assert data.get("ok"), (tool, data.get("error"))
                    used.add(tool)
                    print("OK", tool)
                    return data["data"]

                assert (await call("ult_health"))["ready"]
                assert (await call("ult_fs_list", "."))["count"] == 5
                assert (await call("ult_fs_tree", "."))["count"] == 5
                assert (await call("ult_fs_search", ".", extension=".xlsx"))["count"] == 1
                assert (await call("ult_fs_stat", "scores.xlsx"))["size"] > 0
                assert (await call("ult_fs_read_chunk", "readme.txt", max_bytes=6))["next_offset"] == 6
                assert "周五" in str(await call("ult_office_word_read", "plan.docx"))
                assert "Mean" in str(await call("ult_pdf_read", "notes.pdf"))
                deck = await call("ult_office_pptx_read", "lesson.pptx")
                assert deck["total_pages"] == 2 and "平均值" in str(deck)
                scores = (await call("ult_office_excel_read", "scores.xlsx"))["rows"]
                mean = sum(row[1] for row in scores) / len(scores)
                await call("ult_fs_write_text_new", "report.txt", content=f"平均分 {mean:g}")
                report = (await call("ult_fs_read_text", "report.txt"))["content"]
                assert report == "平均分 90"
                assert used == available and len(used) == 12
                print(f"Verified {len(used)} tools | {report}")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="ultools-classroom-") as tmp:
        anyio.run(check, Path(tmp))
