# Changelog

## [0.5.0](https://github.com/aepfli/flagsmith-tck-testbed/compare/v0.4.0...v0.5.0) (2026-12-07)


### Features

* **features:** pin hide_disabled_flags not hiding a disabled flag ([c9d237e](https://github.com/aepfli/flagsmith-tck-testbed/commit/c9d237edec5287ee38afe22e2a26a9c074da01e7))
* **features:** pin hide_disabled_flags not hiding a disabled flag ([8a9fec6](https://github.com/aepfli/flagsmith-tck-testbed/commit/8a9fec600c704235961b1343a189720de16e01d0)), closes [#5](https://github.com/aepfli/flagsmith-tck-testbed/issues/5)

## [0.4.0](https://github.com/aepfli/flagsmith-tck-testbed/compare/v0.3.0...v0.4.0) (2026-12-07)


### Features

* **tools:** check the scenario steps against what each block was generated from ([fb5199e](https://github.com/aepfli/flagsmith-tck-testbed/commit/fb5199e2b9548f477aaafece603028eefea27e24))


### Bug Fixes

* **configs:** give the gold-tier multivariate override a feature_segment priority ([2efc4db](https://github.com/aepfli/flagsmith-tck-testbed/commit/2efc4db586a41d0f1cc65da66396df4bd1b073c1))
* **features:** check steps against their generated inputs, and cover hash scaling and segment rules ([aa63608](https://github.com/aepfli/flagsmith-tck-testbed/commit/aa636083b15b05f0c6ed16c8e01982ff4ef3a7b6))
* **launchpad:** supervise the Edge Proxy and refuse state changes while it is down ([f246f4b](https://github.com/aepfli/flagsmith-tck-testbed/commit/f246f4b89c695835918d7ea5aba98748e85ed5f4))
* **launchpad:** supervise the Edge Proxy, fail fast while stopped, and skip no-op resets ([373cf0e](https://github.com/aepfli/flagsmith-tck-testbed/commit/373cf0ecf01fe572cc8f9566ea8f1e6364417056))


### Documentation

* check the features against a new Edge Proxy before merging its bump ([02dd742](https://github.com/aepfli/flagsmith-tck-testbed/commit/02dd74293f5d11094ae4fff3cf1e00f349b4a762))
* **features:** stop claiming the generator runs the Edge Proxy's engine ([cbb43e3](https://github.com/aepfli/flagsmith-tck-testbed/commit/cbb43e31f048389d389abd26a412b3d5bca77da3))
* **features:** update the test case counts ([2c4a4e6](https://github.com/aepfli/flagsmith-tck-testbed/commit/2c4a4e6cbd1a3912c87846a5fa781d908b34104e))
* name the aepfli image and module consistently ([a9467f3](https://github.com/aepfli/flagsmith-tck-testbed/commit/a9467f3a21555ac40531b0d47cc516f99daf50aa))

## [0.3.0](https://github.com/aepfli/flagsmith-tck-testbed/compare/v0.2.0...v0.3.0) (2026-12-07)


### ⚠ BREAKING CHANGES

* harnesses must rename the configuration step and the unquoted typed-trait step; see features/STEPS.md, "Changes to the steps".

### Features

* add a Go module that embeds the features, configs and compose file ([28bfb7d](https://github.com/aepfli/flagsmith-tck-testbed/commit/28bfb7d04f99c924866c75a93a91bb02550fb925))
* embed the features, configs and compose file in a Go module ([495726e](https://github.com/aepfli/flagsmith-tck-testbed/commit/495726e0a1cab7028ec937c421331637b2c350bd))
* use the TCK's configuration step and one typed-trait spelling ([3bb276a](https://github.com/aepfli/flagsmith-tck-testbed/commit/3bb276a69371e0fee2f9eccadb671dbc39da2aa2))


### Documentation

* describe how harnesses consume the features ([c9c19b3](https://github.com/aepfli/flagsmith-tck-testbed/commit/c9c19b395a6746b2ba5507410b908c0c423a2525))


### Refactoring

* move named configurations to the repository root ([ede897b](https://github.com/aepfli/flagsmith-tck-testbed/commit/ede897b139eaa2f1ac298354b40755ed8c7d4807))

## [0.2.0](https://github.com/aepfli/flagsmith-tck-testbed/compare/v0.1.0...v0.2.0) (2026-12-07)


### Features

* add cross-SDK Flagsmith features for bucketing, overrides, operators and refresh ([8b9c3f9](https://github.com/aepfli/flagsmith-tck-testbed/commit/8b9c3f91f023a454771d4aa042a56c392376d464))
* **configs:** add before/after documents for refresh features ([ec858c1](https://github.com/aepfli/flagsmith-tck-testbed/commit/ec858c15697c472e05cff7fcefdb52c2e5159eb0))
* **configs:** add environment documents for bucketing features ([a4b7466](https://github.com/aepfli/flagsmith-tck-testbed/commit/a4b7466236162076b7dfc05e0dd2d14ce78c42d4))
* **configs:** add multivariate-segments environment document ([dd1d203](https://github.com/aepfli/flagsmith-tck-testbed/commit/dd1d203609632e9c74f02d487b0885e8a7af3482))
* **configs:** add operators environment document ([a5f0d41](https://github.com/aepfli/flagsmith-tck-testbed/commit/a5f0d41fc9adf71585b0d57c8361aa71016135ff))
* **configs:** add overrides-priority environment document ([af755c3](https://github.com/aepfli/flagsmith-tck-testbed/commit/af755c38ef0fc1dd0999e494d71f5ed173ccaf6a))
* **features:** add Flagsmith bucketing features ([6c100ac](https://github.com/aepfli/flagsmith-tck-testbed/commit/6c100aca2dac0fc811f2c46fc18bb7c65d78b941))
* **features:** add Flagsmith refresh features ([c4e1d47](https://github.com/aepfli/flagsmith-tck-testbed/commit/c4e1d47fd2cf99490534ab7d8b7ea0578ce5548f))
* **features:** add Flagsmith segment operator features ([4cd9554](https://github.com/aepfli/flagsmith-tck-testbed/commit/4cd955423824fef1191a2fcd0f25fe3916289196))
* **features:** add override-priority features with generated expectations ([5b30d5d](https://github.com/aepfli/flagsmith-tck-testbed/commit/5b30d5d1cdb227d002f8d65f9f8ff6d43f44e9f8))
* **features:** cover float32 hashing, id-less variants and decimal split thresholds ([be4067d](https://github.com/aepfli/flagsmith-tck-testbed/commit/be4067d42c6769be9ea78d94992cb7476deba3f8))
* **launchpad:** serve named raw environment documents ([ee754d9](https://github.com/aepfli/flagsmith-tck-testbed/commit/ee754d941ac727448367e02e5abe8bf8eaeb3239))
* **tools:** generate bucketing expectations from the reference engine ([0bf052b](https://github.com/aepfli/flagsmith-tck-testbed/commit/0bf052b2b38a66c9e6ae012074182a481b474eea))
* **tools:** generate operator expectations from the reference engine ([74de001](https://github.com/aepfli/flagsmith-tck-testbed/commit/74de00157ea49aeebc6a5b78e14a46ced8d6fa89))


### Bug Fixes

* **launchpad:** match the control API's error, health and method contract ([a9bf77a](https://github.com/aepfli/flagsmith-tck-testbed/commit/a9bf77ae98e7c4814d16dd673a7be3e5da103d8e))
* **launchpad:** publish environment documents copy-on-write ([eb082fb](https://github.com/aepfli/flagsmith-tck-testbed/commit/eb082fba3cc1ffe81ee98b42f69d2de247f6add3))
* **launchpad:** wait for the proxy to serve a document revision ([797b99a](https://github.com/aepfli/flagsmith-tck-testbed/commit/797b99a1e0860437b41383216023872974950520))


### Documentation

* attribute the canonical flag set to open-feature/spec ([0aaf81d](https://github.com/aepfli/flagsmith-tck-testbed/commit/0aaf81ddabd640443bf1f8b31c4fd00fde8ae0d1))
* bring the findings and README up to the four-language results ([08be1e8](https://github.com/aepfli/flagsmith-tck-testbed/commit/08be1e81d52ff11da4b4afb48f14e5c25cc2901a))
* correct the capability table after the declare-and-fail change ([8677999](https://github.com/aepfli/flagsmith-tck-testbed/commit/8677999562cbfd7e491f0441b840c586da048ba1))
* describe the Flagsmith features ([67cc897](https://github.com/aepfli/flagsmith-tck-testbed/commit/67cc8979d48816377d99d42a27ef0bf039d408c1))
* describe the release and compose setup ([d43d35d](https://github.com/aepfli/flagsmith-tck-testbed/commit/d43d35d2be627c7cdcf5d04282988733cdd7b89a))
* document named configurations and the integrated control API ([296da09](https://github.com/aepfli/flagsmith-tck-testbed/commit/296da09b7d8691b6dd9e57e018c8b7ace89553f0))
* drop a sentence left dangling by the results move ([bde977a](https://github.com/aepfli/flagsmith-tck-testbed/commit/bde977a3e8976b320d87e7cc304b25b40a4a5d17))
* **features:** define steps for operator and refresh features ([e12cb1f](https://github.com/aepfli/flagsmith-tck-testbed/commit/e12cb1fbecb7a7eb2ace72f0154f69b3f50e1f47))
* **features:** define the neutral step vocabulary for Flagsmith features ([4b5b4ac](https://github.com/aepfli/flagsmith-tck-testbed/commit/4b5b4acd31cfa61b89b74e0b14672151427845ff))
* **features:** document the generated Examples columns ([28bd5e5](https://github.com/aepfli/flagsmith-tck-testbed/commit/28bd5e5358abcd1a66be79b2d145b76f4456a3dd))
* **features:** explain the exact-boundary rows in the weight features ([c78cc39](https://github.com/aepfli/flagsmith-tck-testbed/commit/c78cc39822d99afdbacb3e613be8dbd0d15e54c8))
* **features:** list the override-priority steps and tags ([dbd6ee7](https://github.com/aepfli/flagsmith-tck-testbed/commit/dbd6ee7da2b6b829bfea0a078af37eccb0f3855b))
* **features:** merge the step vocabularies into one STEPS.md ([3009817](https://github.com/aepfli/flagsmith-tck-testbed/commit/3009817e58a3255054c90ce6479c5f369cde4d13))
* **features:** name the operators generator's table marker ([3caa416](https://github.com/aepfli/flagsmith-tck-testbed/commit/3caa416c9ae0d1bd96e760be9056c8879cfabe8e))
* **features:** pass traits as top-level context attributes ([b985c00](https://github.com/aepfli/flagsmith-tck-testbed/commit/b985c00b68d358e087e995fe51391f59bb069415))
* **features:** say where a typed trait goes for the JS provider ([0cfbe93](https://github.com/aepfli/flagsmith-tck-testbed/commit/0cfbe9341dd45a7b6df0f43f9f8fee513059f89a))
* halve the README, and lead with what works ([b14b9b0](https://github.com/aepfli/flagsmith-tck-testbed/commit/b14b9b04478f74ddb15537573b8218160359f030))
* **launchpad:** explain FINDINGS.md references inline ([9b0ef52](https://github.com/aepfli/flagsmith-tck-testbed/commit/9b0ef52d5bc856a218909880c8308255c6efe705))
* make the README document the testbed, not the runs ([baa87a0](https://github.com/aepfli/flagsmith-tck-testbed/commit/baa87a069bb72c465e14d7078ff25d83b10a6137))
* make the README document the testbed, not the runs ([d3cfb39](https://github.com/aepfli/flagsmith-tck-testbed/commit/d3cfb39f8556b9c33c3261e3a95b68bbad6acfb6))
* move the research log out of the repository ([3b39cf7](https://github.com/aepfli/flagsmith-tck-testbed/commit/3b39cf77091857be776b21fd2d060823e92a8802))
* record [@string-typing](https://github.com/string-typing) and the results it moved ([2744ebc](https://github.com/aepfli/flagsmith-tck-testbed/commit/2744ebc87b07cd2f53e3aa1c94b8ba7f5e38e4b7))
* rewrite the README for Flagsmith maintainers ([c8d7c65](https://github.com/aepfli/flagsmith-tck-testbed/commit/c8d7c65e3c2473063fe9760ed20fae1842a46368))
* stop repeating in the README what FINDINGS owns ([79f5394](https://github.com/aepfli/flagsmith-tck-testbed/commit/79f53947e0545b7822906d254fcd6de6c8b069c7))


### Refactoring

* **features:** start every override-priority scenario with its configuration step ([303349b](https://github.com/aepfli/flagsmith-tck-testbed/commit/303349bd2a3c966b8217ca56912b466f4eb30d78))
* **launchpad:** make the edge proxy address, config path and command injectable ([9bad653](https://github.com/aepfli/flagsmith-tck-testbed/commit/9bad6530318ed2bdbe198ab56568ca0f15187f0e))
* **tools:** generate every feature's expectations with one script ([7c88a4d](https://github.com/aepfli/flagsmith-tck-testbed/commit/7c88a4d13cc14328cdaec327806fc2fdec37c85f))
* **tools:** move the override-priority generator beside generate-expected.py ([b4c6a4d](https://github.com/aepfli/flagsmith-tck-testbed/commit/b4c6a4dff2a75aadf79a1ab5f66fb05898e139bf))
