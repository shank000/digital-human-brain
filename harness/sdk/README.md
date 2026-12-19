# DeepSeek Harness Python client · DigitalHuman build

Python client modules are unmodified from [DeepSeek Harness dsh-v0.3.0-rc.2](https://github.com/deepseek-ai/deepseek-harness/tree/3c8592f5417a5cb74e52832ac656260f3a3b58ee/python/sdk/src/deepseek_harness), commit `3c8592f5417a5cb74e52832ac656260f3a3b58ee`. See [MIT license](LICENSE.txt).

This local client distribution uses version `0.3.0rc2+digitalhuman.npm`. The project launches the official, separately pinned npm CLI with the `sdk-minimal` profile. The optional Office API, bundled runtime wheel and its download utilities are excluded. This build does not claim to be a published PyPI wheel. Install the runtime with `npm ci --ignore-scripts --no-audit --no-fund` from the parent directory before using it.
