# ULTools · local files for AI on Windows

[![Windows CI](https://github.com/dingchi-dev/ultools-local-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/dingchi-dev/ultools-local-mcp/actions/workflows/test.yml)
[简体中文](README.md) · [Walkthrough in Chinese](USER_GUIDE.md) · [Contributor guide](CONTRIBUTING.md)

ULTools connects a local folder to an MCP client over stdio. Its desktop workbench manages folders, tool permissions, connection tests, and activity history. No folder is open by default. The only file modification available through MCP is creating a new text file. Existing files cannot be overwritten by the write tool.

![Desktop workbench with example data](docs/demo.gif)

## Start in Windows

Install 64-bit Python with Tk. Python 3.12 is recommended. Double-click `start.cmd` in a writable checkout. The first run installs packages in `.venv` and needs Internet access. For command-line setup in PowerShell, use the repository root.

```powershell
.\install.ps1
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m ultools demo
& $py examples\check_classroom.py
& $py examples\classroom.py
& $py -m ultools desktop
```

The first two exercises use disposable data and a local process. The third creates a practice folder under `runtime\classroom`. Switch the workbench to English, add only this folder in **Folders**, review **Tools**, then **Save policy**. Select **Test connection**. For read-only access, disable `ult_fs_write_text_new`.

Use **Connect** to generate an MCP configuration snippet for your client. Merge the entry into your configuration, preserve existing entries and restart the MCP connection. The same snippets are available via `python -m ultools client --format json`, `--format codex`, or `--format vscode` using the virtual environment interpreter.

## Try the tools

```powershell
$dir = (Resolve-Path .\runtime\classroom).Path
& $py -m ultools search $dir --extension xlsx
& $py -m ultools excel "$dir\scores.xlsx"
& $py -m ultools pdf "$dir\notes.pdf"
& $py -m ultools pptx "$dir\lesson.pptx" --max-pages 1
```

The 12 commands are `health`, `list`, `tree`, `search`, `stat`, `read`, `chunk`, `excel`, `word`, `pdf`, `pptx`, and `write`. Run any command with `--help` for parameters. Use `next_offset` for chunked text and `next_page` for PDF or slides. This release extracts text, without OCR. Spreadsheet formulas require stored results.

## Configuration and privacy

An explicit absolute path in `ULTOOLS_CONFIG` selects a policy. Otherwise a source installation reads `config/policy.local.yaml` and falls back to the tracked template. Invalid configuration disables file operations. Denied folders take precedence. Restart active MCP sessions after editing policy.

Local parsing does not make the AI client private. Returned text can be sent to a cloud model. Only allow selected practice folders, use trusted files and keep local configuration and logs private. Processing limits are cooperative. This tool does not isolate document parsers in a sandbox.

For a full Windows test run use `.\install.ps1 -Dev` followed by `& $py -m pytest -q --cov=ultools`. File-link tests depend on local Windows features and permissions.
