# Third-party notices

Tharavu Labs is MIT licensed (see [LICENSE](LICENSE)). It bundles, installs or downloads the following.

## Bundled in the Studio (the web pages inside the package)

| Component | License | Use |
|---|---|---|
| [React](https://react.dev) | MIT | UI |
| [Lucide](https://lucide.dev) | ISC | icons |
| [react-markdown](https://github.com/remarkjs/react-markdown), [remark-gfm](https://github.com/remarkjs/remark-gfm) | MIT | the analyst's answers |
| [highlight.js](https://highlightjs.org) | BSD-3-Clause | code in answers |
| [Tailwind CSS](https://tailwindcss.com) | MIT | styles (build time) |

No fonts are bundled: the Studio uses the system's own.

## Installed with the package (from PyPI, each under its own licence)

FastAPI, Uvicorn, HTTPX, DuckDB, pandas, NumPy, PyArrow, sqlglot, openpyxl, python-pptx, python-docx, Matplotlib,
seaborn, Pillow, pypdf, pypdfium2 (PDFium), formulas, Chroma, scikit-learn, SciPy, joblib, ddgs, trafilatura, lxml,
cryptography, keyring, psutil, tzlocal, the Anthropic SDK, pbixray; database drivers (PyMySQL, psycopg, python-oracledb,
PyMongo; optionally pymssql and the DataStax Cassandra driver); on Windows pywin32, pbidriver and the MCP SDK.

## Downloaded when you use them (not redistributed)

- [LLMDyno](https://github.com/speak2jerome/llmdyno) (MIT) runs the models and provides the logging proxy, the agent
  harness images and the sandbox base image. Through it: [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) and
  the agent harnesses (Pi, OpenCode, Codex CLI, Qwen Code and others), each under its own licence.
- Models you choose from Hugging Face, under their own licences.
- The knowledge base's default embedding model, [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
  (Apache 2.0, as ONNX, fetched once by Chroma into its cache).
- The sandbox image is built on your computer from an LLMDyno harness image plus Python packages from PyPI (DuckDB,
  seaborn, statsmodels, openpyxl, python-pptx and others), each under its own licence.
- Microsoft's Power BI Modeling MCP server, when you use Power BI Desktop (Windows), under Microsoft's terms, which
  you accept in the Studio before it is used.

## Programs it drives when they are on your computer

Docker; Microsoft Power BI Desktop, Word, Excel and PowerPoint (Windows); LibreOffice. None is redistributed.

## Services it calls only when you configure them

Cloud model providers (Anthropic, OpenAI, Google, Amazon Bedrock, Microsoft Foundry, DeepSeek, Moonshot and others)
with your own keys; DuckDuckGo for web search; Tailscale for remote access; an SMTP server for scheduled reports;
OpenRouter's public catalogue for looking up model prices.

## Trademarks

Power BI, Excel, Word, PowerPoint, Windows and Azure are trademarks of Microsoft. Claude is a trademark of Anthropic.
Other names are the trademarks of their owners. Tharavu Labs is not affiliated with or endorsed by any of them.
