# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.10.0](https://github.com/tstapler/docspan/compare/docspan-v0.9.0...docspan-v0.10.0) (2026-12-16)


### Features

* **revisions:** Google Doc revision history, push guard, MCP tools ([#188](https://github.com/tstapler/docspan/issues/188)) ([6d1bb6f](https://github.com/tstapler/docspan/commit/6d1bb6ff1762638830ac1b8d098894aea6b34e96))


### Bug Fixes

* **cli:** exit 2 when push wrote with a warning, 1 only on failure ([#184](https://github.com/tstapler/docspan/issues/184)) ([#197](https://github.com/tstapler/docspan/issues/197)) ([b6df69d](https://github.com/tstapler/docspan/commit/b6df69d596ae6a8f7c54f9e165026fe016bab7bf))
* **config:** reject shared remote_id when a mapping lacks tab_id ([#192](https://github.com/tstapler/docspan/issues/192)) ([#195](https://github.com/tstapler/docspan/issues/195)) ([84a55c5](https://github.com/tstapler/docspan/commit/84a55c584f19f7335c57e67e620d7e2a4cf481bb))
* **google-docs:** report link changes on restyled paragraphs in push --dry-run ([#157](https://github.com/tstapler/docspan/issues/157)) ([#202](https://github.com/tstapler/docspan/issues/202)) ([2a06070](https://github.com/tstapler/docspan/commit/2a06070a703eadb83c5a23d7da63cc76e62ea9e6))
* **google-docs:** report table-cell link changes in push --dry-run ([#213](https://github.com/tstapler/docspan/issues/213)) ([e74c8eb](https://github.com/tstapler/docspan/commit/e74c8eb785064d09f54ac11279dfbf6321a0a3a3))
* **google-docs:** warn on structural pull when an image has no source ([#155](https://github.com/tstapler/docspan/issues/155)) ([#201](https://github.com/tstapler/docspan/issues/201)) ([4e5292b](https://github.com/tstapler/docspan/commit/4e5292bd88a408b020511715d2d0c8172682f409))
* lost-fence follow-ups (false positive, stale .orig, sectioned CLI tests) ([#212](https://github.com/tstapler/docspan/issues/212)) ([6f81e48](https://github.com/tstapler/docspan/commit/6f81e48fc2ffe18a145a4b87cb3dd85922c0ba56))
* **pull:** don't false-conflict a sectioned mapping on a restyled, unchanged section ([#205](https://github.com/tstapler/docspan/issues/205)) ([#209](https://github.com/tstapler/docspan/issues/209)) ([b1b38d1](https://github.com/tstapler/docspan/commit/b1b38d10fc4a4baed63e58ff2cfbccc994dfa0c2))
* **push:** don't block on a style upgrade with no anchored comment ([#183](https://github.com/tstapler/docspan/issues/183)) ([#200](https://github.com/tstapler/docspan/issues/200)) ([5560266](https://github.com/tstapler/docspan/commit/55602669989ec672ac16aa84c81cef102ee7dcce))
* **push:** don't leave a blank or empty bullet when rewriting a table ([#190](https://github.com/tstapler/docspan/issues/190)) ([#203](https://github.com/tstapler/docspan/issues/203)) ([4917038](https://github.com/tstapler/docspan/commit/49170389b3cd9ee65584ec804b4f87386d0f7d85))
* **push:** don't report unchanged mermaid images as changes ([#193](https://github.com/tstapler/docspan/issues/193)) ([#196](https://github.com/tstapler/docspan/issues/196)) ([89a7812](https://github.com/tstapler/docspan/commit/89a7812ba859b796a5229b801a1b4840713193a7))
* **sync:** don't hide raw-HTML blank-line edits in the style gate ([#198](https://github.com/tstapler/docspan/issues/198)) ([4229912](https://github.com/tstapler/docspan/commit/4229912ba3e87b78a3db5d56a5e0c7109c1f07aa))
* **sync:** don't report a restyled, unchanged remote as a merge ([#185](https://github.com/tstapler/docspan/issues/185)) ([#199](https://github.com/tstapler/docspan/issues/199)) ([8ef32e8](https://github.com/tstapler/docspan/commit/8ef32e89e5b7ff84077adda1d745908bab3dc3e8))
* **sync:** keep local markdown style on fast-forward pull ([#194](https://github.com/tstapler/docspan/issues/194)) ([60b5786](https://github.com/tstapler/docspan/commit/60b5786693fbcd3c9abcdbe45fb9afca1ccdbe44))

## [0.9.0](https://github.com/tstapler/docspan/compare/docspan-v0.8.7...docspan-v0.9.0) (2026-11-02)


### Features

* create Google Docs and tabs declaratively from config ([#174](https://github.com/tstapler/docspan/issues/174)) ([efbdb47](https://github.com/tstapler/docspan/commit/efbdb4731aab42906cfea43dbe8c88d0ecbdd35d))
* **google-docs:** report link/inline-style-only changes in push --dry-run ([#177](https://github.com/tstapler/docspan/issues/177)) ([9141e7a](https://github.com/tstapler/docspan/commit/9141e7a65e653d65f3abfb2b5cbb0076e168ebad))
* **google-docs:** reverse cross-doc Doc URLs to repo-relative links on pull ([#179](https://github.com/tstapler/docspan/issues/179)) ([6398626](https://github.com/tstapler/docspan/commit/6398626dbcdd76650b9233d6ad923e62f974d86b))
* **map:** add --parent-tab to create nested tabs with --new-tab-in ([#180](https://github.com/tstapler/docspan/issues/180)) ([ac9821c](https://github.com/tstapler/docspan/commit/ac9821ca9832430f2a1be5f49329df4a5125a838))


### Bug Fixes

* **cli:** reject --new-tab-in tab titles over 50 chars before calling the API ([#173](https://github.com/tstapler/docspan/issues/173)) ([64f869f](https://github.com/tstapler/docspan/commit/64f869f34de4b0bf5a607277c068d2fc40d33297))
* **google-docs:** find mermaid sidecar on merge/preview pull and warn on unrecoverable images ([#182](https://github.com/tstapler/docspan/issues/182)) ([b4cf277](https://github.com/tstapler/docspan/commit/b4cf277ee6ce11e76e5c64654e5cf06ce1363da4))
* **google-docs:** keep text/spans invariant in paragraph, heading, list and blockquote parsing ([#170](https://github.com/tstapler/docspan/issues/170)) ([d14d4aa](https://github.com/tstapler/docspan/commit/d14d4aabc042fab33712c462c70a5755075bb536))
* **google-docs:** preserve code spans in first-push table cells and merge split links on pull ([#178](https://github.com/tstapler/docspan/issues/178)) ([cdf9c60](https://github.com/tstapler/docspan/commit/cdf9c60ca1417b7830c796aff75c7c6db156bc27))
* **google-docs:** retry push once on requiredRevisionId conflict ([#175](https://github.com/tstapler/docspan/issues/175)) ([068e4ec](https://github.com/tstapler/docspan/commit/068e4ec38233835c1fef942fc40e86ca69c7de31))

## [0.8.7](https://github.com/tstapler/docspan/compare/docspan-v0.8.6...docspan-v0.8.7) (2026-10-20)


### Bug Fixes

* **google-docs:** fence multi-line code blocks on the default (no tab_id) pull path ([#167](https://github.com/tstapler/docspan/issues/167)) ([c58d048](https://github.com/tstapler/docspan/commit/c58d048e4084e43f6befb6a7bfd748ae90ca99bc))
* **google-docs:** keep text/spans invariant in paragraph, heading, list and blockquote parsing ([#168](https://github.com/tstapler/docspan/issues/168)) ([1a582fd](https://github.com/tstapler/docspan/commit/1a582fd98f50ebfccb30ab3973c0b403964c7ca6))
* **google-docs:** warn on relative links with no mapping entry ([#154](https://github.com/tstapler/docspan/issues/154)) ([#165](https://github.com/tstapler/docspan/issues/165)) ([dee2e9f](https://github.com/tstapler/docspan/commit/dee2e9f5ea22d988a0c3d30a50ad0c000eab4e9e))

## [0.8.6](https://github.com/tstapler/docspan/compare/docspan-v0.8.5...docspan-v0.8.6) (2026-09-30)


### Bug Fixes

* **google-docs:** migrate-sectioned's diverged error names the mismatch and skips a no-op pull suggestion ([#164](https://github.com/tstapler/docspan/issues/164)) ([6dfe6ea](https://github.com/tstapler/docspan/commit/6dfe6ea65391e91563049952abd5df5fd30bd695))
* **google-docs:** scope migrate-sectioned's live split to Mapping.tab_id ([#162](https://github.com/tstapler/docspan/issues/162)) ([7468e1b](https://github.com/tstapler/docspan/commit/7468e1b44ae6f1d99d260593fc147f3ac3aec8aa))

## [0.8.5](https://github.com/tstapler/docspan/compare/docspan-v0.8.4...docspan-v0.8.5) (2026-09-28)


### Bug Fixes

* don't let consecutive fast-forward/merge pulls clobber the .orig backup ([#150](https://github.com/tstapler/docspan/issues/150)) ([c6e16a5](https://github.com/tstapler/docspan/commit/c6e16a55e4799f5f1596d8306511b03467151b62))

## [0.8.4](https://github.com/tstapler/docspan/compare/docspan-v0.8.3...docspan-v0.8.4) (2026-09-26)


### Bug Fixes

* **google-docs:** separate consecutive person smart-chips with a space ([#147](https://github.com/tstapler/docspan/issues/147)) ([c054b74](https://github.com/tstapler/docspan/commit/c054b74f21661c56f293882987ac9437a981ad7d))

## [0.8.3](https://github.com/tstapler/docspan/compare/docspan-v0.8.2...docspan-v0.8.3) (2026-09-25)


### Bug Fixes

* back up local file unconditionally before fast-forward pull overwrite ([#144](https://github.com/tstapler/docspan/issues/144)) ([7e3f556](https://github.com/tstapler/docspan/commit/7e3f5565a25f42fb38feeb2c44d7cb826e197fdb))
* **google-docs:** carry a tab's inlineObjects through resolve_document_tab ([#146](https://github.com/tstapler/docspan/issues/146)) ([6253c77](https://github.com/tstapler/docspan/commit/6253c772839d7c9505a73227d0e696488e01fc20)), closes [#140](https://github.com/tstapler/docspan/issues/140)
* **google-docs:** stop crushing mermaid diagram text on push ([#141](https://github.com/tstapler/docspan/issues/141)) ([420178e](https://github.com/tstapler/docspan/commit/420178e5560f46e144eb89a1282eddda7e15e8ec))

## [0.8.2](https://github.com/tstapler/docspan/compare/docspan-v0.8.1...docspan-v0.8.2) (2026-09-23)


### Bug Fixes

* **google-docs:** resize existing mermaid diagrams in place on re-push ([#138](https://github.com/tstapler/docspan/issues/138)) ([852baad](https://github.com/tstapler/docspan/commit/852baad49ea4562553fa5b6791e171985c1e2edc))
* **google-docs:** stop dropping blank lines inside pushed fenced code blocks ([#135](https://github.com/tstapler/docspan/issues/135)) ([0666387](https://github.com/tstapler/docspan/commit/0666387ff9350389bf19f6b0946f0adb4d6a6e98))

## [0.8.1](https://github.com/tstapler/docspan/compare/docspan-v0.8.0...docspan-v0.8.1) (2026-09-22)


### Bug Fixes

* **google-docs:** real pull --dry-run + docspan sync + paragraph spacing ([#132](https://github.com/tstapler/docspan/issues/132)) ([fde5bed](https://github.com/tstapler/docspan/commit/fde5bedd71a016638fe9002b9fdfcbd043c7ab00))

## [0.8.0](https://github.com/tstapler/docspan/compare/docspan-v0.7.0...docspan-v0.8.0) (2026-09-19)


### Features

* **google-docs:** new-tab mapping + auto-size/center mermaid diagrams ([#128](https://github.com/tstapler/docspan/issues/128)) ([799294a](https://github.com/tstapler/docspan/commit/799294a659daaab2fc665d70a01caa911c206434))

## [0.7.0](https://github.com/tstapler/docspan/compare/docspan-v0.6.1...docspan-v0.7.0) (2026-09-18)


### Features

* **google-docs:** support creating and mapping into a new tab ([#125](https://github.com/tstapler/docspan/issues/125)) ([92f4fe3](https://github.com/tstapler/docspan/commit/92f4fe33226339bc712732562dcc080362a3f935))

## [0.6.1](https://github.com/tstapler/docspan/compare/docspan-v0.6.0...docspan-v0.6.1) (2026-09-18)


### Bug Fixes

* address code-review findings from [#120](https://github.com/tstapler/docspan/issues/120) (pageless / docspan.yaml) ([#121](https://github.com/tstapler/docspan/issues/121)) ([2106faf](https://github.com/tstapler/docspan/commit/2106faf2a4bf56e38bbf9550f84b6cb591bb4ba3))
* **cli:** default docspan map title to file's H1, not basename ([#123](https://github.com/tstapler/docspan/issues/123)) ([1325292](https://github.com/tstapler/docspan/commit/13252928ca9eac977ea938b961109162ef6a65bb))

## [0.6.0](https://github.com/tstapler/docspan/compare/docspan-v0.5.0...docspan-v0.6.0) (2026-09-18)


### Features

* **gdocs-sectioned-migrate:** wire migrate-sectioned CLI and pull --to-sectioned (Epic 5) ([4f96b1f](https://github.com/tstapler/docspan/commit/4f96b1f58ab3667b21051fdddb00791a2b1a4086))
* **google-docs:** add blockquote identity fields to paragraph diff model (Epic 1) ([2b31ddf](https://github.com/tstapler/docspan/commit/2b31ddfcd1d3aa62b170818ca8a5dd95f966df95))
* **google-docs:** cache rendered mermaid PNGs on disk ([#112](https://github.com/tstapler/docspan/issues/112)) ([8c13a03](https://github.com/tstapler/docspan/commit/8c13a039b309f52833294c034f1aebf16d016f74))
* **google-docs:** pull native blockquote styling back to markdown (Epic 3) ([20aabc9](https://github.com/tstapler/docspan/commit/20aabc9cd64fbef48180219bbf60334f853d0693))
* **google-docs:** push blockquotes as native indent/borderLeft styling (Epic 2) ([06881a5](https://github.com/tstapler/docspan/commit/06881a51909cc5bab09d5b61cf58046045262070))
* **google-docs:** warn and add CI signal for legacy blockquote style upgrades (Epic 4) ([984a2e8](https://github.com/tstapler/docspan/commit/984a2e8bc24e48372e321bbf53008079bcc58c5c))


### Bug Fixes

* **cli:** pass full mapping set to cross-doc link resolver on single-file push ([c86dadb](https://github.com/tstapler/docspan/commit/c86dadb532600fd1580e8556a7e0409dac3e44e2))
* **gdocs-sectioned-migrate:** address verify-review blockers ([0c01490](https://github.com/tstapler/docspan/commit/0c0149075111a56aafb8fd2659582fe2ef6364a0))
* **google-docs:** comprehensive fix for pull-side image/format lossiness ([#114](https://github.com/tstapler/docspan/issues/114)) ([9dd4834](https://github.com/tstapler/docspan/commit/9dd4834c49cdc5a5a7c427c6a49bce9590898948))
* **google-docs:** decompose target-side duplicate nodes in replace blocks ([#118](https://github.com/tstapler/docspan/issues/118)) ([e518b14](https://github.com/tstapler/docspan/commit/e518b14d0a820a2a1cb6de25b92deb76d67cd885))
* **google-docs:** drop unresolvable new images instead of emitting an empty insertInlineImage uri ([#111](https://github.com/tstapler/docspan/issues/111)) ([bc1883d](https://github.com/tstapler/docspan/commit/bc1883dc995b7887f04c08e3d33ab226bf8649cd))
* **google-docs:** report unreadable bookmark/tab links on tab-scoped pull ([#107](https://github.com/tstapler/docspan/issues/107)) ([be048ca](https://github.com/tstapler/docspan/commit/be048ca00d5e4c40e5d9e617666517d87accb6ae))
* **google-docs:** tolerate 8-bit RGB quantization in blockquote border detection ([2898434](https://github.com/tstapler/docspan/commit/2898434b5edc2511e552d71ef01ea7393f22ab50))

## [Unreleased]

* **google-docs:** removed the `docspan lint`/style-guide warning against `>` blockquotes now that push emits native blockquote styling instead of literal `>`-prefixed text; if a rendering edge case still misrenders a quote post-push, spot it via `push --dry-run`'s structural diff or by visually inspecting the pushed Doc, since no automated check remains for it.

## [0.5.0](https://github.com/tstapler/docspan/compare/docspan-v0.4.0...docspan-v0.5.0) (2026-08-14)


### Features

* **google-docs:** sectioned sync for large document mappings ([#106](https://github.com/tstapler/docspan/issues/106)) ([fe12122](https://github.com/tstapler/docspan/commit/fe121229c8b6b957254020fd2c06241f7506aa80))


### Bug Fixes

* **ci:** dispatch PyPI publish from release-please via workflow_dispatch ([e76ffb8](https://github.com/tstapler/docspan/commit/e76ffb8547bfd7d2d2b453a64a5fb3899445fc5f))
* **confluence:** report internal anchors instead of writing a link to nowhere ([#105](https://github.com/tstapler/docspan/issues/105)) ([cd38f24](https://github.com/tstapler/docspan/commit/cd38f2415e37814e071a180182454d761cfcbfa9))
* **google-docs:** reset table cell paragraph style to NORMAL_TEXT on fill ([e6db797](https://github.com/tstapler/docspan/commit/e6db797d51746c738586c3cab171367e23bd5be0))

## [0.4.0](https://github.com/tstapler/docspan/compare/docspan-v0.3.0...docspan-v0.4.0) (2026-08-13)


### Features

* **docspan:** add docspan map command and push auto-create for unmapped files ([#80](https://github.com/tstapler/docspan/issues/80)) ([aa4258b](https://github.com/tstapler/docspan/commit/aa4258b3ff381c3e6afc389ad55c426abb5850ba))
* **google-docs:** add inline image push/pull support ([#101](https://github.com/tstapler/docspan/issues/101)) ([e5256af](https://github.com/tstapler/docspan/commit/e5256afa18076051b891f44511786e4f2750a489))
* **google-docs:** render mermaid diagrams as inline PNGs on push ([9298d1b](https://github.com/tstapler/docspan/commit/9298d1b0c645231056571a2c5afaa296e14d751b))


### Bug Fixes

* **config:** round-trip YAML comments on save_config writes ([780ddcc](https://github.com/tstapler/docspan/commit/780ddcc18b760f184627eb9c9a2b870249c6ed51))
* **confluence:** confirm mermaid render pipeline is a stub, not a rasterizer ([#94](https://github.com/tstapler/docspan/issues/94)) ([fb5ca80](https://github.com/tstapler/docspan/commit/fb5ca8002e91e050447766d7e498ff30eadae9dc))
* **google-docs:** bound difflib's cubic-ish blowup on duplicate-heavy documents ([#84](https://github.com/tstapler/docspan/issues/84)) ([834df71](https://github.com/tstapler/docspan/commit/834df71d2737b09ee68b14dd1f509bc3928249da))
* **google-docs:** distinguish delete-and-reinsert churn from real removal in push preview ([#86](https://github.com/tstapler/docspan/issues/86)) ([052b64d](https://github.com/tstapler/docspan/commit/052b64d591bc88ab6962e5173c2494b2fedab1c3))
* **google-docs:** escape backticks in monospace spans on both pull paths ([#103](https://github.com/tstapler/docspan/issues/103)) ([74d007d](https://github.com/tstapler/docspan/commit/74d007d162d511641650d2afb8b9f8b482c3e48e))
* **google-docs:** land PR [#70](https://github.com/tstapler/docspan/issues/70) restyle repair, verify AC0-8 (issue [#52](https://github.com/tstapler/docspan/issues/52)) ([#99](https://github.com/tstapler/docspan/issues/99)) ([8203c93](https://github.com/tstapler/docspan/commit/8203c93567a3d962bb3bb5754338298260f610aa))
* **google-docs:** order same-anchor insert groups after restyle/delete groups ([#83](https://github.com/tstapler/docspan/issues/83)) ([b8eace0](https://github.com/tstapler/docspan/commit/b8eace0505f7196eeb5bfe659f2d284a4b8c07ad))
* **google-docs:** render multi-paragraph table cells as HTML tables ([#79](https://github.com/tstapler/docspan/issues/79)) ([45e072d](https://github.com/tstapler/docspan/commit/45e072de2ae845443d6b5862a6c70234a55fb501))
* **google-docs:** resolve cross-tab heading anchors on push ([#102](https://github.com/tstapler/docspan/issues/102)) ([c1be541](https://github.com/tstapler/docspan/commit/c1be541d7e8d227369367ac8d99700405ac31195))
* **google-docs:** resolve relative cross-document markdown links to target Google Doc URLs ([#98](https://github.com/tstapler/docspan/issues/98)) ([27e7f15](https://github.com/tstapler/docspan/commit/27e7f1551549d7bff9d64b5e43abfd09f4f19e36))
* **google-docs:** richer at-risk-comment warning, no anchor migration ([#92](https://github.com/tstapler/docspan/issues/92)) ([#95](https://github.com/tstapler/docspan/issues/95)) ([be854db](https://github.com/tstapler/docspan/commit/be854db8cc4dd5a8252685847455e51d444decee))
* **google-docs:** split/preserve fenced code blocks in list items and blockquotes ([#87](https://github.com/tstapler/docspan/issues/87)) ([0a01f9f](https://github.com/tstapler/docspan/commit/0a01f9f6c927489c9234049aed56b4fe8c895b58))
* **google-docs:** stop force-push from corrupting tab-scoped checkbox docs ([#97](https://github.com/tstapler/docspan/issues/97)) ([63ab43b](https://github.com/tstapler/docspan/commit/63ab43bc755dad67ce22d516b6ea4f1eaeba9c3e))
* **google-docs:** stop replace branch from duplicating the doc-end-clamped newline ([#85](https://github.com/tstapler/docspan/issues/85)) ([68f0de9](https://github.com/tstapler/docspan/commit/68f0de985be5b13df0d4e1b3c4b0177a2e0eced8))

## [0.3.0](https://github.com/tstapler/docspan/compare/docspan-v0.2.0...docspan-v0.3.0) (2026-08-11)


### Features

* **gdocs:** keep inline styling inside table cells ([#51](https://github.com/tstapler/docspan/issues/51)) ([880eeb1](https://github.com/tstapler/docspan/commit/880eeb1feb3a3f700a1641f360abf5bc32cab191)), closes [#49](https://github.com/tstapler/docspan/issues/49)
* **google-docs:** add Google Doc tab support (tab_id) ([#14](https://github.com/tstapler/docspan/issues/14)) ([cee1db6](https://github.com/tstapler/docspan/commit/cee1db6dde0c957088159339527a6b8dbef70b47))
* **google-docs:** resolve internal markdown anchors to heading links ([#36](https://github.com/tstapler/docspan/issues/36)) ([5faaa6c](https://github.com/tstapler/docspan/commit/5faaa6c7ded880eba048d20807ff76a4a5f480a8))
* **google-docs:** restyle a paragraph in place instead of retyping it ([edf0b13](https://github.com/tstapler/docspan/commit/edf0b13520aa1a60b1fb02ee51dc1bd4a967c412))


### Bug Fixes

* **cli:** accept --config and --prefix before the subcommand as well as after ([00f6524](https://github.com/tstapler/docspan/commit/00f65241e41c5bb2deec5642eb36e8ea64a58744))
* **gdocs:** stop a repeated line stealing a live heading's identity ([#50](https://github.com/tstapler/docspan/issues/50)) ([2992d39](https://github.com/tstapler/docspan/commit/2992d3974dc9f7dea2547b5b8b3881f7c141f810))
* **google-docs:** align pass 2 by content so trimmed deletes can't mis-style ([ba56e08](https://github.com/tstapler/docspan/commit/ba56e08b7cc482c6bd569e9e5560e1c71a768ebf))
* **google-docs:** append past the last node without merging it into the last paragraph ([1aef861](https://github.com/tstapler/docspan/commit/1aef861981ee95463e7c2c9caa67bf32d90c9d2a))
* **google-docs:** apply inline styling when it is the only change ([c205552](https://github.com/tstapler/docspan/commit/c205552aed5c0f483ba5213bd39f2aff16587efe))
* **google-docs:** clear the inherited bullet on inserted non-list paragraphs ([dda8a50](https://github.com/tstapler/docspan/commit/dda8a505e8f822c077478656158b87cf6d74132b))
* **google-docs:** insert before a Table/ToC/SectionBreak into the body, not into it ([701e2d0](https://github.com/tstapler/docspan/commit/701e2d01433e9efc2c42a159ffb4f92d90972c56))
* **google-docs:** keep the paragraph newline out of the spans ([#35](https://github.com/tstapler/docspan/issues/35)) ([f73272a](https://github.com/tstapler/docspan/commit/f73272a0422e5c525a63bcedb6cb68fdb7ff517b))
* **google-docs:** make push idempotent for documents with fenced code blocks ([#41](https://github.com/tstapler/docspan/issues/41)) ([e98406e](https://github.com/tstapler/docspan/commit/e98406e2858958421c3bdf5e17c94f880056e540))
* **google-docs:** make render_prefix part of node/content identity ([#67](https://github.com/tstapler/docspan/issues/67)) ([6205850](https://github.com/tstapler/docspan/commit/62058503c38372dec7de64e4a8ea1b6603c7c2fc))
* **google-docs:** normalize away the render glyph Docs writes before a native code block ([#48](https://github.com/tstapler/docspan/issues/48)) ([31b4edd](https://github.com/tstapler/docspan/commit/31b4edd1bc944f1b48605d3a1ffe0d2283e161fe))
* **google-docs:** order pass-1 requests by their anchor, not their own index ([58e2b6a](https://github.com/tstapler/docspan/commit/58e2b6af2271dc200c225c39c44d1a567ae5722a))
* **google-docs:** pair Nth live table with Nth target regardless of emptiness ([#77](https://github.com/tstapler/docspan/issues/77)) ([46f96b6](https://github.com/tstapler/docspan/commit/46f96b6982bfade9656c09ea543bcdf9b692e876))
* **google-docs:** prefer a code-rendered node over a duplicate-text prose node ([#75](https://github.com/tstapler/docspan/issues/75)) ([5853566](https://github.com/tstapler/docspan/commit/5853566d4aaa3f57755373bccdaedde42709e9c5))
* **google-docs:** project empty paragraphs out of the diff instead of deleting them ([d8b1b5f](https://github.com/tstapler/docspan/commit/d8b1b5feb56439da34ae7be64c092b80927c30a7))
* **google-docs:** project the re-fetched live doc before pass-2 style alignment ([#69](https://github.com/tstapler/docspan/issues/69)) ([cf36561](https://github.com/tstapler/docspan/commit/cf36561b953e7d2c2da4c11f60c2a74bca3a2259))
* **google-docs:** recover native checkbox checked state on pull via markdown export ([#78](https://github.com/tstapler/docspan/issues/78)) ([c7352f7](https://github.com/tstapler/docspan/commit/c7352f79d38c19c092ade81cf1368dc3c72ad853))
* **google-docs:** render @-mention person chips as name/email text ([#15](https://github.com/tstapler/docspan/issues/15)) ([f5d7427](https://github.com/tstapler/docspan/commit/f5d742758855aeab435c50fba3a1cb51b9a79eef))
* **google-docs:** render fenced code blocks on tab-scoped pull instead of per-line inline code ([#74](https://github.com/tstapler/docspan/issues/74)) ([3bae98a](https://github.com/tstapler/docspan/commit/3bae98ac01007ca33288c6d87b2bf8288291c216))
* **google-docs:** render TITLE/SUBTITLE as headings instead of silently demoting them ([cc6cd0b](https://github.com/tstapler/docspan/commit/cc6cd0b6e8fdb8337cfa871f77c4466445041922))
* **google-docs:** report a dropped over-long span, and share the delete-trim arithmetic ([daa77a6](https://github.com/tstapler/docspan/commit/daa77a6398f9ed967deef1376b39d73e66050aea))
* **google-docs:** stop deleting the newline that anchors a table/ToC/section break ([9eba496](https://github.com/tstapler/docspan/commit/9eba496ee1d4db3fb788e910c359d9487f217baa))
* **google-docs:** stop replace inserts from duplicating a clamp-spared newline ([#76](https://github.com/tstapler/docspan/issues/76)) ([f440f68](https://github.com/tstapler/docspan/commit/f440f68b3fcd9fce0333dfb95b60a40e5638c7e3))

## [0.2.0](https://github.com/tstapler/docspan/compare/docspan-v0.1.0...docspan-v0.2.0) (2026-07-22)


### Features

* Add Railway Volume support for persistent state storage ([3a4b76e](https://github.com/tstapler/docspan/commit/3a4b76eb0cbc14afa02f3aa3de2c4607808fad9f))
* Add retry mechanism and improved error handling for Google Drive API ([e8a7b5f](https://github.com/tstapler/docspan/commit/e8a7b5f177ad2c3b8a356852eceb827326f8ce76))
* Auto-reload Google Sheet mappings on each sync cycle ([a2647c6](https://github.com/tstapler/docspan/commit/a2647c6c1435eb5624a389a4e673a57ead012123))
* **config:** XDG storage paths + central config with project prefixes ([#7](https://github.com/tstapler/docspan/issues/7)) ([0aa9165](https://github.com/tstapler/docspan/commit/0aa9165d24df95386b514d283cf846a2cdc809f7))
* **confluence:** port adf/markdown/services from markdown-confluence ([e9d1a85](https://github.com/tstapler/docspan/commit/e9d1a85a9747ac75a6d95d6351d18483297726a4))
* **google_docs:** checklist round-trip + comment/glyph-risk push gate ([#8](https://github.com/tstapler/docspan/issues/8)) ([bd2a885](https://github.com/tstapler/docspan/commit/bd2a885d6a2e18b758f12fc4a2aaf588c045d059))
* **google_docs:** docspan comments respond — reply/resolve round-trip ([#13](https://github.com/tstapler/docspan/issues/13)) ([7a662ed](https://github.com/tstapler/docspan/commit/7a662edb14b6f0078fcca110023cfc7e54724726))
* **google-docs:** add per-user OAuth auth option ([#4](https://github.com/tstapler/docspan/issues/4)) ([830369c](https://github.com/tstapler/docspan/commit/830369cba1817224ae0d02f0b14b6a84de84a4eb))
* **google-docs:** push markdown tables and inline links/formatting ([#3](https://github.com/tstapler/docspan/issues/3)) ([5b74246](https://github.com/tstapler/docspan/commit/5b74246eb1070355b39c5e84292e59f443457875))
* **google-docs:** read comments into a {file}.comments.md sidecar on pull ([#5](https://github.com/tstapler/docspan/issues/5)) ([aca2264](https://github.com/tstapler/docspan/commit/aca226412ef74c80603678d7ae1defaa25e38954))
* scaffold markgate package from google-docs-obsidian-sync fork ([44dd3c5](https://github.com/tstapler/docspan/commit/44dd3c586a670b4689154b2db9bc6cb8673d9702))
* **sync:** Google Docs structural-diff push, Confluence comments, three-way merge ([9a20e34](https://github.com/tstapler/docspan/commit/9a20e3452f2d92a240128d7c8e2f9c4b63a547f9))


### Bug Fixes

* **ci:** add __future__ annotations for Python 3.9 compat in test ([9ceca65](https://github.com/tstapler/docspan/commit/9ceca65ca5ad2040c1c2ec215fc097b02ba1a0c4))
* **ci:** apply ruff autofix across all src and test files ([bee2784](https://github.com/tstapler/docspan/commit/bee2784b940d872045ce33faf0ce53f65150d80d))
* **ci:** resolve ruff lint failures and enable Actions PR creation ([8727e7b](https://github.com/tstapler/docspan/commit/8727e7bcabf1ddec4b4116b06e605ff24d0eaffe))
* **google-docs:** don't drop blockquote paragraphs on push ([#9](https://github.com/tstapler/docspan/issues/9)) ([e3b2597](https://github.com/tstapler/docspan/commit/e3b259799acfcdaa7f884edb49633f349860a978))
* **google-docs:** fix inline-style paragraph misalignment on push ([#10](https://github.com/tstapler/docspan/issues/10)) ([4f79ef8](https://github.com/tstapler/docspan/commit/4f79ef8b4669eee4d6fe361af5bae68bb4486019))
* **google-docs:** fix mid-document insert off-by-one causing paragraph merges ([#12](https://github.com/tstapler/docspan/issues/12)) ([c74bea2](https://github.com/tstapler/docspan/commit/c74bea2d6464df0c19abce31a39aea0bc18d1e46))
* **google-docs:** restore inline styling and unwrap redirect links on pull ([#11](https://github.com/tstapler/docspan/issues/11)) ([b90466c](https://github.com/tstapler/docspan/commit/b90466cd9765a290b02634bbe9b3869185e308bc))
* Improve nested list indentation in Google Docs to Markdown conversion ([d6a7539](https://github.com/tstapler/docspan/commit/d6a7539d4beade3426e5d0db838f1d9974f7294b))
* Remove CONFIG_YAML dependency, prefer individual env vars ([d5d5d4a](https://github.com/tstapler/docspan/commit/d5d5d4ae25a7c1d7a213071f968eba56a9289da3))
* Resolve service account storage quota error by storing sync state locally ([00e9cb6](https://github.com/tstapler/docspan/commit/00e9cb65033dfb6cca8e0aae2258cde458cfb342))

## [Unreleased]

### Added
- **google-docs:** internal markdown anchors (`[A1](#a1-current-state)`) now resolve to
  Google Docs heading links instead of being written as a `#fragment` URL the Doc cannot
  follow. Slugs follow `github-slugger`, checked against vectors generated from the real
  implementation. `TITLE`/`SUBTITLE` paragraphs count as anchor targets, and both the
  modern `Link.heading` and the legacy `Link.headingId` union members are read, so an
  anchor survives a pull whether or not the fetch used `includeTabsContent`.
- **google-docs:** an anchor that names no heading is written as plain text with no link
  and reported — `docspan push --dry-run` lists it, `docspan push` exits non-zero with a
  warning naming the anchor and the heading anchors that *are* available. It is never
  written as a link a reader can click and land nowhere, and never reported as a clean ✓.
- **google-docs:** both pull paths now emit the heading's slug. A default (no `tab_id`) pull
  goes through Drive's HTML export, which carries the Doc's opaque `#h.abc123` through
  verbatim; it is upgraded to the slug, so the pulled markdown works as markdown.
- **google-docs:** a tab-scoped structural pull now renders an ordered-list glyph
  (`DECIMAL`/`ZERO_DECIMAL`/`ALPHA`/`UPPER_ALPHA`/`ROMAN`/`UPPER_ROMAN`) as `1.`/`2.`/…
  instead of a plain `-` bullet, numbered per `(listId, nestingLevel)` in document order.
  One-way: push has no ordered-list concept (every markdown list becomes an unordered
  bullet regardless of source syntax), so a round-trip through push still loses the
  numbering — pre-existing, unconditional on both pull paths, not introduced by this fix.
- **google-docs:** a Markdown `> ...` blockquote now pushes as a native indented,
  left-bordered paragraph (`indentStart`/`borderLeft`) instead of literal `>` text, and
  pulling it back reconstructs the `> ` prefix from that styling, byte-for-byte round trip
  for plain, nested, list-in-quote, and code-fence-in-quote quotes. A Doc still carrying a
  pre-migration literal-`>` blockquote pulls unchanged and is migrated to the native styling
  the next time its file is pushed for any reason — a one-time rewrite that, like any other
  paragraph rewrite, drops comments anchored to it (see the comments-destroyed limitation
  below).

### Changed
- **google-docs:** pass 2 parses and aligns the document once per push instead of three
  times. The discarded work sat inside the window between pass 2's read and its write, where
  a concurrent edit costs a conflict on a document pass 1 has already changed.

### Known limitations
Each of these is tracked as a follow-up rather than half-addressed here.
- An anchor into a heading in a *different tab* of the same document cannot be resolved and
  is reported unresolved. The flat `headingId` member resolves against the tab named in the
  request, so expressing one needs the tabs-aware `Link.heading` member.
- A tab-scoped structural pull cannot express a `bookmark`/`bookmarkId` link or a link to a
  tab (including one inside a table cell — cells route through the same link parsing as
  everywhere else). These are absent from the pulled file, but reported: `pull` names each
  unreadable kind in its message rather than dropping them in silence.
- Confluence writes an internal anchor as a literal `#fragment` href, which it does not
  resolve. `push` now reports this as a warning naming the anchor(s) instead of shipping it
  silently; the href itself is unchanged, since no live instance was available to establish
  what Confluence actually generates for a heading.
- An anchor that resolves to nothing is written as plain text, so a later pull replaces the
  author's `[text](#anchor)` with `text`. The push reports it; nothing does afterwards.
- Such a push exits non-zero on every run, with no flag to suppress it.
- A heading containing an HTML entity reference (`## Team &amp; process`) or inline HTML
  (`## <code>push()</code> …`) is slugged from the markdown *source* rather than the rendered
  text, so its slug differs from GitHub's. Because duplicate numbering depends on the
  headings before it, that can land an anchor on a neighbouring heading. Pre-existing; a fix
  attempt was reverted on this branch because it needs the slug text and the
  document text separated, which is its own change.

## [0.1.0] - 2026-06-07

### Added
- `docspan push` — push local markdown files to Google Docs or Confluence
- `docspan pull` — pull remote documents into local markdown files with three-way merge
- `docspan status` — show current mapping status in a table
- `docspan auth setup` — interactive authentication setup for `google_docs` and `confluence` backends
- `docspan conflicts list` — list files with unresolved merge conflicts
- `docspan conflicts resolve` — resolve merge conflicts with `remote`, `local`, or `merged` strategy
- Google Docs backend: push and pull via Google Docs API (service account auth)
- Confluence backend: push and pull via Atlassian REST API (API token auth)
- Three-way merge for bidirectional sync conflict detection
- Confluence comment sidecar: pull writes inline and footer comments to `{file}.comments.md`
- `markgate.yaml` config file format with per-mapping direction control (`push`/`pull`/`both`)
- Sync state tracking via `.markgate-state.json` and content-addressed base store in `.markgate-base/`

### Known Limitations
- Google Docs: comments on edited paragraphs are destroyed on push (paragraph-level diff; comments on unchanged paragraphs are preserved)
- Push: no image support — local image files cannot be pushed to Google Docs or Confluence
- Push: no table support — markdown tables are not rendered in Google Docs
- Confluence: requires an Atlassian API token; no OAuth flow
- Confluence: comment sidecar (`{file}.comments.md`) is informational only; comments cannot be pushed back
- Config file is named `markgate.yaml` (not `docspan.yaml`) and state file is `.markgate-state.json` (not `.docspan-state.json`). These will be renamed in v0.2.0.

[Unreleased]: https://github.com/tstapler/docspan/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/tstapler/docspan/releases/tag/v0.1.0
