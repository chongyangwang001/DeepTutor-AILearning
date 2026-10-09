# Third-party notices

## CSSwitch

- Project: [SuperJJ007/CSSwitch](https://github.com/SuperJJ007/CSSwitch)
- Source commit: `4e0af6ba7909dca22f1257b168172ecbe4af4836`
- License: MIT
- Copyright: Copyright (c) 2026 shanjunjie
- Adapted concepts: PKCE loopback login, auth generations, atomic credential updates, model-catalog cache invalidation, and redacted operation states.

DeepTutor's Codex OAuth support draws on the design concepts listed above and
implements them independently against DeepTutor's own settings directory, model
catalog, and provider lifecycle. The MIT license text from that source commit
follows:

```text
MIT License

Copyright (c) 2026 shanjunjie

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

## DeepTutor 上游项目

- Project: [HKUDS/DeepTutor](https://github.com/HKUDS/DeepTutor)
- License: Apache-2.0
- Role: This repository is a derivative project built on the upstream
  DeepTutor agent runtime, capabilities, tools, Web workspace, document
  processing and learning features.

The repository keeps the upstream Apache 2.0 license and citation information
in [`LICENSE`](LICENSE) and [`CITATION.cff`](CITATION.cff). The institution,
campus, student, textbook, assessment and point-billing modules are additional
project changes and are not part of the upstream release.

## Dependency attribution

The main runtime and frontend dependencies are declared in [`pyproject.toml`](pyproject.toml)
and [`web/package.json`](web/package.json). Their individual license files are
distributed by the dependency packages. The project README lists the primary
dependencies and links to their repositories; this file records the explicit
adaptation notice above and the CSSwitch design reference. New copied code or
design adaptations must be added here before release.
