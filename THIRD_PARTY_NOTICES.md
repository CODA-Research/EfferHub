# Third-party notices

Efferhub is Apache-2.0. The Python packages below are installed by `pip install .` and are not part of the Efferhub copyright. Images and models listed under "Used but not included" are downloaded by the person running the software. This repository does not redistribute them.

## Python packages

Regenerate this table from a clean environment after a dependency change:

```bash
python3 -m venv /tmp/efferhub-licenses
/tmp/efferhub-licenses/bin/pip install .
/tmp/efferhub-licenses/bin/pip install pip-licenses
/tmp/efferhub-licenses/bin/pip-licenses --format=markdown --with-urls
```

The command also prints this project and `setuptools`. Those two rows are left out of the table. This project is Apache-2.0. `setuptools` is the build tool pip uses to install the package. It is not imported when Efferhub runs. Its licence file is the MIT licence. `pip-licenses` 5.x reported both rows as `UNKNOWN` because the package metadata has no `License` classifier it knows how to read. `uvloop` had a blank URL in that output. The link below is its project page.

No package in this install was reported as GPL, AGPL, or LGPL. `certifi` is MPL-2.0.

| Name               | Version    | License                                              | URL                                                                                |
|--------------------|------------|------------------------------------------------------|------------------------------------------------------------------------------------|
| Jinja2             | 3.1.6      | BSD License                                          | https://github.com/pallets/jinja/                                                  |
| MarkupSafe         | 3.0.4      | BSD-3-Clause                                         | https://github.com/pallets/markupsafe/                                             |
| PyYAML             | 6.0.5      | MIT; MIT License                                     | https://pyyaml.org/                                                                |
| SQLAlchemy         | 2.1.10     | MIT                                                  | https://www.sqlalchemy.org                                                         |
| annotated-doc      | 0.0.7      | MIT                                                  | https://github.com/fastapi/annotated-doc                                           |
| annotated-types    | 0.8.0      | MIT                                                  | https://github.com/annotated-types/annotated-types                                 |
| anyio              | 4.16.0     | MIT                                                  | https://anyio.readthedocs.io/en/stable/versionhistory.html                         |
| bcrypt             | 3.2.2      | Apache License, Version 2.0; Apache Software License | https://github.com/pyca/bcrypt/                                                    |
| beautifulsoup4     | 4.15.0     | MIT License                                          | https://www.crummy.com/software/BeautifulSoup/bs4/                                 |
| certifi            | 2026.11.20 | MPL-2.0; Mozilla Public License 2.0 (MPL 2.0)        | https://github.com/certifi/python-certifi                                          |
| cffi               | 2.1.1      | MIT-0                                                | https://cffi.readthedocs.io/en/latest/whatsnew.html                                |
| charset-normalizer | 3.5.3      | MIT                                                  | https://github.com/jawah/charset_normalizer/blob/master/CHANGELOG.md               |
| click              | 8.5.1      | BSD-3-Clause                                         | https://github.com/pallets/click/                                                  |
| cryptography       | 51.0.1     | Apache-2.0 OR BSD-3-Clause                           | https://github.com/pyca/cryptography                                               |
| defusedxml         | 0.7.1      | PSFL; Python Software Foundation License             | https://github.com/tiran/defusedxml                                                |
| fastapi            | 0.168.4    | MIT                                                  | https://github.com/fastapi/fastapi                                                 |
| flatbuffers        | 26.12.11   | Apache 2.0                                           | https://google.github.io/flatbuffers/                                              |
| h11                | 0.16.0     | MIT; MIT License                                     | https://github.com/python-hyper/h11                                                |
| httpcore           | 1.0.9      | BSD-3-Clause                                         | https://www.encode.io/httpcore/                                                    |
| httptools          | 0.9.0      | MIT                                                  | https://github.com/MagicStack/httptools                                            |
| httpx              | 0.29.0     | BSD-3-Clause                                         | https://github.com/encode/httpx                                                    |
| idna               | 3.22       | BSD-3-Clause                                         | https://github.com/kjd/idna                                                        |
| itsdangerous       | 2.2.0      | BSD License                                          | https://github.com/pallets/itsdangerous/                                           |
| magika             | 1.0.3      | Apache Software License; Apache-2.0                  | https://github.com/google/magika                                                   |
| markdownify        | 1.2.4      | MIT License                                          | http://github.com/matthewwithanm/python-markdownify                                |
| markitdown         | 0.1.10     | MIT                                                  | https://github.com/microsoft/markitdown                                            |
| mattermostdriver   | 7.3.2      | MIT                                                  | https://github.com/Vaelor/python-mattermost-driver                                 |
| numpy              | 2.4.6      | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0   | https://numpy.org                                                                  |
| onnxruntime        | 1.32.0     | MIT License                                          | https://onnxruntime.ai                                                             |
| opentelemetry-api  | 1.46.2     | Apache-2.0                                           | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api |
| packaging          | 26.4       | Apache-2.0 OR BSD-2-Clause                           | https://github.com/pypa/packaging                                                  |
| passlib            | 1.9.6      | BSD-3-Clause                                         | https://github.com/notypecheck/passlib                                             |
| pdfminer.six       | 20260107   | MIT                                                  | https://github.com/pdfminer/pdfminer.six                                           |
| pdfplumber         | 0.11.11    | MIT License                                          | https://github.com/jsvine/pdfplumber                                               |
| pillow             | 13.0.0     | MIT-CMU                                              | https://python-pillow.org                                                          |
| prometheus_client  | 0.27.0     | Apache-2.0 AND BSD-2-Clause                          | https://github.com/prometheus/client_python                                        |
| protobuf           | 7.37.1     | BSD-3-Clause                                         | https://developers.google.com/protocol-buffers/                                    |
| pycparser          | 3.12       | BSD-3-Clause                                         | https://github.com/eliben/pycparser                                                |
| pydantic           | 2.14.4     | MIT                                                  | https://github.com/pydantic/pydantic                                               |
| pydantic-settings  | 2.16.4     | MIT                                                  | https://github.com/pydantic/pydantic-settings                                      |
| pydantic_core      | 2.50.5     | MIT                                                  | https://github.com/pydantic                                                        |
| pypdfium2          | 5.16.0     | BSD-3-Clause, Apache-2.0, dependency licenses        | https://github.com/pypdfium2-team/pypdfium2                                        |
| python-dotenv      | 1.2.4      | BSD-3-Clause                                         | https://github.com/theskumar/python-dotenv                                         |
| python-multipart   | 0.0.37     | Apache-2.0                                           | https://github.com/Kludex/python-multipart                                         |
| requests           | 2.34.2     | Apache Software License; Apache-2.0                  | https://github.com/psf/requests                                                    |
| soupsieve          | 4.1.6      | MIT                                                  | https://github.com/facelessuser/soupsieve                                          |
| sqlmodel           | 0.0.51     | MIT                                                  | https://github.com/fastapi/sqlmodel                                                |
| starlette          | 1.11.2     | BSD-3-Clause                                         | https://github.com/Kludex/starlette                                                |
| typing-inspection  | 0.4.5      | MIT                                                  | https://github.com/pydantic/typing-inspection                                      |
| typing_extensions  | 4.16.0     | PSF-2.0                                              | https://github.com/python/typing_extensions                                        |
| urllib3            | 2.8.1      | MIT                                                  | https://github.com/urllib3/urllib3/blob/main/CHANGES.rst                           |
| uvicorn            | 0.58.0     | BSD-3-Clause                                         | https://uvicorn.dev/                                                               |
| uvloop             | 0.24.0     | Apache Software License; MIT License                 | https://github.com/MagicStack/uvloop                                                                            |
| watchfiles         | 1.3.0      | MIT; MIT License                                     | https://github.com/samuelcolvin/watchfiles                                         |
| websockets         | 17.4       | BSD-3-Clause                                         | https://github.com/python-websockets/websockets                                    |

## Included in this repository

The dashboard does not load a CDN. These files are stored under `src/efferhub/web/vendor/`.

### Bootstrap 5.3.2

Files: `bootstrap.min.css`, `bootstrap.bundle.min.js`, `bootstrap.LICENSE`.

https://github.com/twbs/bootstrap

```
The MIT License (MIT)

Copyright (c) 2011-2023 The Bootstrap Authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

### Alpine.js 3.14.9

Files: `alpine.min.js`, `alpine.LICENSE`.

https://github.com/alpinejs/alpine

```
# MIT License

Copyright © 2019-2021 Caleb Porzio and contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Used but not included

These components are pulled or downloaded by the person who installs Efferhub. They are not in this source tree.

| Component | Licence | Notes |
|-----------|---------|-------|
| Mattermost Team Edition, compiled releases | MIT | https://docs.mattermost.com/product-overview/faq-license |
| PostgreSQL | PostgreSQL License | https://www.postgresql.org/about/licence/ |
| Ollama | MIT | https://github.com/ollama/ollama |
| Caddy | Apache-2.0 | https://github.com/caddyserver/caddy |

Container images named in `compose.yaml` (`mattermost/mattermost-team-edition`, `postgres`, `ollama/ollama`, `caddy`, `python`) are pulled from their registries at install time.

Models are downloaded by the user through Ollama. The quickstart models are `qwen3:1.7b` and `mxbai-embed-large`. The published studies used `qwen3:14b`.

| Model | Licence | Library page |
|-------|---------|--------------|
| Qwen3 | Apache-2.0 | https://ollama.com/library/qwen3 |
| mxbai-embed-large | Apache-2.0 | https://ollama.com/library/mxbai-embed-large |
| Llama 3 | Meta Llama 3 Community License | https://ollama.com/library/llama3 |

Mattermost is a trademark of Mattermost, Inc. See the README.
