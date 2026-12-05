# Changelog

## [0.6.0](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.5.2...v0.6.0) (2026-12-05)

### 🌟 版本亮點

* **Agent 自己做的檔案，Web 能上傳的地方都能放：** 以前 Agent 在工具箱裡畫好的圖，只能設成資產主圖或分鏡圖，衍生造型、尾幀這些位置放不進去。現在 Web 能手動上傳的位置都能放：圖片可以設成資產主圖、衍生造型、角色與商品參考圖、分鏡圖、尾幀、宮格合成圖和風格參考圖；音訊與影片可以加進 BGM 庫、音效庫，或設成角色參考音訊、分鏡影片和參考影片單元。放進去的檔案和手動上傳一樣會檢查格式、留下版本紀錄。(#88)
* **Agent 設定的尾幀不再顯示成網頁操作：** 以前 Agent 換掉尾幀時，畫面會把這次變更當成有人在網頁上改的。(#88)

---

### 🌟 Highlights

* **Files the Agent makes can go anywhere the Web takes uploads:** before, an image the Agent drew in its toolbox could only become an asset sheet or a storyboard image, so places like derivative outfits and end frames were out of reach. Now it can fill every place a user can upload to on the Web: images can become asset sheets, derivative outfits, character and product reference images, storyboard images, end frames, grid composites and the style reference; audio and video can join the BGM and sound-effect libraries, or become character reference audio, shot videos and reference video units. Files go through the same checks and version history as a manual upload. (#88)
* **End frames set by the Agent no longer show up as Web edits:** before, when the Agent replaced an end frame, the interface treated it as a change someone made on the Web. (#88)


### ✨ 新功能

* **agent:** let the Agent put toolbox files anywhere the Web allows uploads ([#88](https://github.com/HazelnutParadise/ArcReelStudio/issues/88)) ([680e4ed](https://github.com/HazelnutParadise/ArcReelStudio/commit/680e4edb753e7046ee5bb560ff35dd703a3790de))

## [0.5.2](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.5.1...v0.5.2) (2026-12-05)

### 🌟 版本亮點

* **Agent 的命令在更多主機上能跑：** 有些主機（例如 Ubuntu 24.04 的預設設定）用 Docker 部署時，Agent 執行的每條命令都會失敗，連列出檔案都不行，工具箱也用不了。現在用官方 Compose 部署就能正常執行，不用改主機設定。(#86)

### ⬆️ 升級注意事項

* 不用 Docker、直接把 ArcReel 裝在 Linux 主機上時，伺服器啟動會多檢查一項沙箱條件。主機不符合的話會顯示 `SANDBOX_NESTED_USERNS_BLOCKED` 並停止啟動，以前則是能啟動、但 Agent 的命令全部失敗。照錯誤訊息改主機設定，或改用 Docker 部署。
* 不要把 `docker.sock` 掛進 ArcReel 容器：容器裡 Agent 的命令連得到它，等於把主機的 Docker 交給 Agent。官方 Compose 沒有掛。

---

### 🌟 Highlights

* **Agent commands run on more hosts:** on some hosts (for example Ubuntu 24.04 with its default settings), every command the Agent ran in a Docker deployment failed, even listing files, so the toolbox could not be used. Deployments with the official Compose file now run them normally, with no host change. (#86)

### ⬆️ Upgrade notes

* When ArcReel runs directly on a Linux host instead of in Docker, startup checks one more sandbox requirement. If the host doesn't meet it, the server stops with `SANDBOX_NESTED_USERNS_BLOCKED`; before, it started but every Agent command failed. Change the host setting as the message says, or switch to the Docker deployment.
* Don't mount `docker.sock` into the ArcReel container: the Agent's commands inside it could reach it, which hands the host's Docker to the Agent. The official Compose file doesn't mount it.


### 🐛 錯誤修正

* **agent:** run Bash in Docker on hosts that limit nested user namespaces ([#86](https://github.com/HazelnutParadise/ArcReelStudio/issues/86)) ([57c2f96](https://github.com/HazelnutParadise/ArcReelStudio/commit/57c2f96210763d4de21155fa8742d5ea6ae4e49e))

## [0.5.1](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.5.0...v0.5.1) (2026-12-05)

### 🌟 版本亮點

* **升級前開的對話也找得到工具箱：** 0.5.0 之前就開的 Agent 對話不會拿到新的工具箱說明，Agent 知道要用工具箱，卻找不到它在哪。現在每個模式的 Agent 設定都直接寫出工具箱的位置，舊對話下一輪就能用。(#84)

---

### 🌟 Highlights

* **Older conversations can find the toolbox:** an Agent conversation opened before 0.5.0 never got the new toolbox instructions, so the Agent knew to use the toolbox but couldn't find it. Each mode's Agent profile now names the toolbox location, so older conversations can use it from their next turn. (#84)


### 🐛 錯誤修正

* **agent:** name the toolbox location in each mode profile ([#84](https://github.com/HazelnutParadise/ArcReelStudio/issues/84)) ([e03d342](https://github.com/HazelnutParadise/ArcReelStudio/commit/e03d3421d74c96cb51663ca3d42b062851ea6135))

## [0.5.0](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.4.0...v0.5.0) (2026-12-05)

### 🌟 版本亮點

* **Agent 工具箱：** 每個專案和工作台都有一個工具箱，Agent 可以在裡面自己寫程式、安裝套件，留著下次繼續用。內建工具做不到的事，例如還沒設定圖片模型，Agent 可以寫程式畫圖，再把圖設成角色、場景、道具、商品或分鏡的圖片。換圖跟網頁上傳走同一條路，也會記進版本紀錄。(#82)
* **Codex 和 Grok 引擎也能執行命令：** 這兩個引擎現在也能執行命令，沙箱規則和 Claude 引擎一樣。沒有沙箱可用的環境（例如 Windows）不開放執行命令。(#82)
* **看得到工具箱用了多少空間：** 「專案設定 → Agent 配置」和「設定 → 帳號與成員」會顯示工具箱占用的空間，可以一鍵清空。只能檢視專案的成員不能清空。(#82)

### ⬆️ 升級注意事項

* Agent 執行的命令現在只讀得到目前的專案（工作台 Agent 只讀得到自己的工作台），讀不到其他專案、其他使用者的資料，也讀不到伺服器帳號家目錄裡的登入資料（例如 `~/.ssh`、`~/.config`）。之前請 Agent 用命令讀別的專案檔案的做法要改成先把檔案放進目前的專案。
* 工具箱放在各專案資料夾的 `.arcreel/toolbox`，裝的套件多了會占不少磁碟空間，可以到上面的設定頁清空，Agent 需要時會重新建立。匯出專案時不包含工具箱。

---

### 🌟 Highlights

* **Agent toolbox:** every project and the workspace get a toolbox where the Agent can write its own programs and install packages, and keep them for later sessions. When the built-in tools can't do something, for example when no image model is set up, the Agent can draw an image with a program and set it as a character, scene, prop, product or storyboard image. This goes through the same path as a web upload and appears in version history. (#82)
* **Codex and Grok can run commands:** both engines can now run commands, under the same sandbox rules as the Claude engine. Where no sandbox is available (for example on Windows), running commands stays off. (#82)
* **See how much space the toolbox uses:** Project settings → Agent profile and Settings → Accounts & members show the toolbox's disk usage with a button to clear it. Members with view-only access can't clear it. (#82)

### ⬆️ Upgrade notes

* Commands the Agent runs can now read only the current project (the workspace Agent only its own workspace). They can no longer read other projects, other users' data, or sign-in files in the server account's home folder (such as `~/.ssh` and `~/.config`). If you had the Agent read another project's files with a command, put the files into the current project first.
* The toolbox lives in each project folder under `.arcreel/toolbox`. Installed packages can take a lot of disk space; clear it from the settings pages above and the Agent rebuilds it when needed. Project export does not include the toolbox.


### ✨ 新功能

* **agent:** Agent toolbox: write and run its own programs in a sandbox ([#82](https://github.com/HazelnutParadise/ArcReelStudio/issues/82)) ([ef09f4c](https://github.com/HazelnutParadise/ArcReelStudio/commit/ef09f4ca419dff6169aa8909bace797e4e0493fc)), closes [#75](https://github.com/HazelnutParadise/ArcReelStudio/issues/75)

## [0.4.0](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.3.0...v0.4.0) (2026-11-30)

### 🌟 版本亮點

* **語音輸入：** 專案 Agent 和工作台 Agent 的輸入框多了麥克風按鈕。錄音在你自己的伺服器上用聯發科 Breeze-ASR-25 轉成文字，放進輸入框讓你確認後再送出。有顯示卡時自動使用，在「設定 → 一般」可以關掉語音輸入或不用顯示卡。(#67)
* **Agent 能自己設定風格與專案資料：** 專案 Agent 可以選風格模版、把專案裡的某張圖設為風格參考圖、修改專案標題與簡介，不用再請你去設定頁。風格還沒設定時，製作計畫會在資產圖那一步提醒。(#73)
* **劇本照集標題直接分集：** 成品劇本有「第N集」「Episode N」這類標題時，分集會直接照標題切，不再交給模型判斷。集與集之間的分隔線歸前一集，長篇原文也可以先存成檔案再上傳。(#71)
* **故事時間與更貼近原文的提示詞：** 故事設定多了「故事時間」（季節、月份、時段），寫提示詞時會照著用，不會在二月的故事裡出現蟬鳴。畫面上的文字照抄原文，鏡頭運動和動作描述互相矛盾時會提醒。(#72)
* **Agent 的回報更清楚：** 確認內容後會列出實際登記的資產；劇本規劃漏列的新資產會自動補上，分鏡編號從 1 開始；還沒出圖就修改提示詞時不再提示要重新生成；製作計畫預設只回報下一步、卡住的原因和異常。(#70)
* **Agent 一次串起多個步驟：** 後一步要用前一步結果、中間不需要你確認的操作，Agent 可以在一次呼叫裡做完，回應更快，也更省用量。(#74)
* **Markdown 排版：** 創作構想、唯讀的故事設定與創作靈感、專案卡片都會顯示排好版的標題、粗體與清單；編輯創作構想時才看到原始語法。(#66)
* **專案卡片可以編輯描述：** 卡片選單的「編輯」可以修改名稱與描述，描述清空後卡片改顯示故事大綱。(#64)
* **交接帶進乾淨的構想：** 從工作台 Agent 進入專案時，帶進來的是整理好的構想，不再混進對話裡的提問。(#69)

### ⬆️ 升級注意事項

* 第一次按麥克風時，伺服器會下載約 3.1 GB 的語音模型到資料資料夾的 `models/`，請預留磁碟空間。Docker 部署時模型存在資料卷裡，重建容器不用重新下載。
* 既有專案的「故事時間」是空的。可以在故事設定裡直接填，或從原文重新生成故事設定。填了之後，用到它的劇本會標成需要更新。
* 已經有資產圖的專案，讓 Agent 換風格時，舊的圖不會自動重畫；Agent 會告訴你有幾張圖是用舊風格做的，要重畫哪些由你決定。

---

### 🌟 Highlights

* **Voice input:** the project Agent and the workspace Agent get a microphone button. Your recording is transcribed on your own server with MediaTek's Breeze-ASR-25 and put into the message box for you to check before sending. It uses a graphics card when there is one; Settings → General can turn voice input or GPU use off. (#67)
* **The Agent sets the style and project details:** the project Agent can pick a style template, use an image in the project as the style reference, and edit the project title and description, without sending you to the settings page. While no style is set, the production plan says so at the asset images step. (#73)
* **Screenplays split at their episode headings:** when a finished screenplay has headings such as 「第N集」 or "Episode N", episodes are cut at those headings without asking the model. A separator between episodes stays with the earlier episode, and long sources can be saved as a file first and then uploaded. (#71)
* **Story time and prompts closer to the source:** the story setting gains a story time (season, month, time of day) that prompt writing follows, so a February story gets no summer cicadas. On-screen text is copied from the source, and contradictions between camera movement and action are flagged. (#72)
* **Clearer Agent receipts:** confirming content lists the assets actually registered; new assets a script plan forgot to list are added automatically and shots start at 1; editing a prompt before any image exists no longer asks for regeneration; the production plan reports only the next step, what blocks it and anything unusual by default. (#70)
* **Several steps in one go:** when a step needs the result of the previous one and nothing in between needs your confirmation, the Agent can do them in one call, which is faster and uses less. (#74)
* **Markdown formatting:** the story idea, the read-only story setting and creative brief, and project cards show formatted headings, bold text and lists; the raw syntax appears only while editing the story idea. (#66)
* **Edit a card's description:** Edit in the card menu changes the name and the description; with the description cleared, the card shows the story synopsis. (#64)
* **A clean idea at handoff:** entering a project from the workspace Agent brings in a tidied-up idea instead of the chat's questions. (#69)

### ⬆️ Upgrade notes

* The first time you press the microphone, the server downloads a voice model of about 3.1 GB into `models/` in the data folder, so leave disk space for it. In Docker it lives in the data volume and survives rebuilding the container.
* Story time is empty in existing projects. Fill it in the story setting, or regenerate the story setting from the source. Once it is set, scripts that use it are marked as needing an update.
* In projects that already have asset images, changing the style through the Agent does not redraw them; the Agent tells you how many images use the old style, and you choose which to redraw.


### ✨ 新功能

* **agent:** add local voice input to the Agent composers ([#67](https://github.com/HazelnutParadise/ArcReelStudio/issues/67)) ([6d1d3f0](https://github.com/HazelnutParadise/ArcReelStudio/commit/6d1d3f05bba03eec6a0502f5d21f43830f93e7c1))
* **agent:** clearer tool receipts for confirm, promotion, prompt edits and workflow plan ([4484eda](https://github.com/HazelnutParadise/ArcReelStudio/commit/4484edaad33e80c0ddc5aea663cd593bc28be66c))
* **agent:** clearer tool receipts for confirm, promotion, prompt edits and workflow plan ([10e1e4e](https://github.com/HazelnutParadise/ArcReelStudio/commit/10e1e4ed0e1ad22b7c601bc68a08a2c09444f0d6))
* **agent:** let the Agent run a chain of tools in one call, with later steps using earlier results ([#74](https://github.com/HazelnutParadise/ArcReelStudio/issues/74)) ([f870cc9](https://github.com/HazelnutParadise/ArcReelStudio/commit/f870cc9b23559fe3f287691f59369dc70d94a9dc))
* **agent:** let the project Agent set style, style reference image and project card ([ecdc165](https://github.com/HazelnutParadise/ArcReelStudio/commit/ecdc165fa7ed92abcf2ebb7141ba7a6879e75205))
* **agent:** let the project Agent set style, style reference image and project card ([cd99e1f](https://github.com/HazelnutParadise/ArcReelStudio/commit/cd99e1fcc020b53dd8340169692ef0029da9d064))
* **episodes:** split at explicit episode headings and upload sources from uploads/ ([5049bc6](https://github.com/HazelnutParadise/ArcReelStudio/commit/5049bc6cfd7d60294d4eaa4c1e31e4a518474150))
* **episodes:** split screenplays at their episode headings, keep separators with the previous episode, upload long sources from uploads/ ([5e1b8b0](https://github.com/HazelnutParadise/ArcReelStudio/commit/5e1b8b08d4c8db81013a50a5edf81d4bcd9845c9))
* **lobby:** edit a project's card description from the card menu ([e1c9d89](https://github.com/HazelnutParadise/ArcReelStudio/commit/e1c9d89dc67074dfcb8f2e5f52ee7c7fc66da8f2))
* **lobby:** edit a project's card description from the card menu ([d4056a7](https://github.com/HazelnutParadise/ArcReelStudio/commit/d4056a788e49d2388b0f9ef687d041043291d0a7))
* **overview:** render Markdown in the story idea, read-only story text and project cards ([672dd9a](https://github.com/HazelnutParadise/ArcReelStudio/commit/672dd9a391582ca088332fe1db8c7a78e88df104))
* **overview:** render Markdown in the story idea, read-only story text and project cards ([4fb2e35](https://github.com/HazelnutParadise/ArcReelStudio/commit/4fb2e35b3f1652bb15b3a878b2814a9c226b153b))
* **prompts:** story time, visual fidelity rules and authored-prompt consistency checks ([251d39b](https://github.com/HazelnutParadise/ArcReelStudio/commit/251d39b27fd3a840dfddf20cfb0243302b876e34))
* **prompts:** story time, visual fidelity rules and prompt consistency checks ([9dd146f](https://github.com/HazelnutParadise/ArcReelStudio/commit/9dd146f3d9cd88dd3611198f7e50fe5356483ba3))


### 🐛 錯誤修正

* **agent:** point users to the 分集 page to read the full source ([cf276ef](https://github.com/HazelnutParadise/ArcReelStudio/commit/cf276ef01803eba663156b3383efaa41a5241c53))
* **agent:** point users to the 分集 page to read the full source ([1d10fa3](https://github.com/HazelnutParadise/ArcReelStudio/commit/1d10fa3d185dc0e6bf5048197cf25c8376900711))
* **agent:** register set_style_image with both hosts and the chat UI, skip the style hint when the project is unreadable ([b9ac8ec](https://github.com/HazelnutParadise/ArcReelStudio/commit/b9ac8ecff364f8747b19790685a0923b6384133e))
* **i18n:** say 故事大綱 instead of 梗概 in the Traditional Chinese interface ([aedb320](https://github.com/HazelnutParadise/ArcReelStudio/commit/aedb3207987524a5ff68dd2790d59b9af7910829))
* **i18n:** say 故事大綱 instead of 梗概 in the Traditional Chinese interface ([248f80f](https://github.com/HazelnutParadise/ArcReelStudio/commit/248f80f755c14d47b7731e59038588ad83ec5549))
* **overview:** hide Done while the story idea is still empty and wait for the card title in the Markdown card scenario ([3325a27](https://github.com/HazelnutParadise/ArcReelStudio/commit/3325a27898cc4cc69cb05db4a9e85885ea6ffbfb))
* **overview:** keep editing the story idea until Done and keep card Markdown non-interactive ([2e173d0](https://github.com/HazelnutParadise/ArcReelStudio/commit/2e173d01356b0658665c1cb2148ad7f9add4c0c2))
* **workspace:** hand a clean story idea over instead of the last chat reply ([ae35b13](https://github.com/HazelnutParadise/ArcReelStudio/commit/ae35b134888d407cb9ccbb6e0d98ee058883c5fb))
* **workspace:** hand a clean story idea over instead of the last chat reply ([37fc043](https://github.com/HazelnutParadise/ArcReelStudio/commit/37fc0436bb7a025c1e626f367dac90623688665d))

## [0.3.0](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.2.0...v0.3.0) (2026-11-29)

### 🌟 版本亮點

* **創作構想：** 劇情演繹與旁白解說專案多了「創作構想」，放在專案概覽最上面，可以直接修改，也能多人同時編輯。從工作台 Agent 進入專案時，聊出來的構想會帶進這裡；專案裡已經有構想時會接在後面，不會蓋掉。(#60)
* **故事設定可以從構想整理：** 梗概、類型、主題與世界觀會依構想和原文一起整理，只有構想、還沒有原文也能生成。構想改過之後，概覽會提醒故事設定還沒跟上，按一下就能重新整理。(#60)
* **Agent 會幫你維護構想：** 給專案 Agent 新的素材或想法時，它會把新內容融進構想並說明改了哪裡，再請你重新整理故事設定。(#60)
* **空專案也能從構想開始：** 歡迎頁可以直接寫下構想，按「從構想開始」就會整理出故事設定。(#62)
* **專案卡片顯示梗概：** 卡片沒有另外寫描述時，會顯示故事設定的梗概，跟著故事調整更新。(#60)

### ⬆️ 升級注意事項

* 在 0.2.0 從工作台交接、勾了「把構想寫成專案描述」的專案，構想還在卡片描述裡，不會自動搬過去。請把那段文字貼進專案概覽的「創作構想」，再按「從構想重新生成」更新故事設定。

---

### 🌟 Highlights

* **Story idea:** drama and narration projects get a story idea at the top of the project overview. You can edit it directly, and several people can edit it at once. Entering a project from the workspace Agent brings the idea from the chat along; if the project already has an idea, the new one is added after it instead of replacing it. (#60)
* **Story setting from the idea:** the synopsis, genre, theme and world are drawn from the idea and the source together, and the idea alone is enough to generate them. After the idea changes, the overview says the story setting has not caught up, and one click regenerates it. (#60)
* **The Agent keeps the idea up to date:** when you give the project Agent new material or ideas, it works them into the story idea, says what changed, and asks you to regenerate the story setting. (#60)
* **Start an empty project from an idea:** the welcome page has a box for the idea; starting from it produces a story setting right away. (#62)
* **Cards show the synopsis:** a project card without a description written for it shows the story synopsis, which follows the story as it changes. (#60)

### ⬆️ Upgrade notes

* Projects handed over in 0.2.0 with "Save the idea as the project description" ticked still keep that idea in the card description; it is not moved automatically. Paste it into the story idea on the project overview, then regenerate the story setting from the idea.


### ✨ 新功能

* **overview:** let an empty project start from a story idea on the welcome page ([b448021](https://github.com/HazelnutParadise/ArcReelStudio/commit/b4480217d92e70b2e3c551bb7ebd38c732b86b47))
* **overview:** let an empty project start from a story idea on the welcome page ([3766628](https://github.com/HazelnutParadise/ArcReelStudio/commit/37666280fdf01dc6f82b80e7d195d1a5ec3a88df))
* **project:** keep the handed-over idea as a project source and show the synopsis on cards ([1da8a62](https://github.com/HazelnutParadise/ArcReelStudio/commit/1da8a62e6a0fc442b400629831c2b17b25be0c73))
* **project:** keep the handed-over idea as a project source and show the synopsis on cards ([15470bb](https://github.com/HazelnutParadise/ArcReelStudio/commit/15470bb7962927cc7d35348789afd26b45075f2d))


### 🐛 錯誤修正

* **overview:** clear the welcome idea saving flag in finally ([cb04523](https://github.com/HazelnutParadise/ArcReelStudio/commit/cb04523064ae61a8f81338a5af0816958e5a60ce))
* **project:** clear the lagging-story-setting hint after any story edit and report the real idea length ([4265eed](https://github.com/HazelnutParadise/ArcReelStudio/commit/4265eed373e38188e487afe9e34cb1131bdf4e05))
* **project:** flag a story setting that lags behind the idea and append handed-over ideas ([e22276a](https://github.com/HazelnutParadise/ArcReelStudio/commit/e22276af13101fb535afb3c7ff9ecf38d282df67))

## [0.2.0](https://github.com/HazelnutParadise/ArcReelStudio/compare/v0.1.0...v0.2.0) (2026-11-28)

### 🌟 版本亮點

* **成員權限：** 帳號分成管理員、可編輯全部、一般成員三種。可以只把某個專案或整個系列開放給成員，並設成「可編輯」或「只能檢視」。任務、用量、回收區與 Agent 對話紀錄，都只顯示自己有權限的專案。(#53)
* **媒體也要權限：** 專案的圖片與影片要登入才看得到，也只看得到有權限的專案，畫面上照常顯示，不必另外操作。(#58)
* **工作台 Agent：** 不用先進專案，就能請 Agent 發想題材、建立專案與系列、修改專案名稱與描述、整理專案。移到回收區等動作會先在對話裡請你確認。每段對話只有建立的人看得到。(#56)
* **Agent 只在自己的專案裡動作：** 專案 Agent 碰不到其他專案，也不能建立 API 金鑰或修改帳號與系統設定。(#53)
* **繁體中文更完整：** 錯誤訊息、生成失敗原因、連線測試結果都會跟著介面語言顯示，不再混進簡體字。(#51)
* **Claude 訂閱改到連線中心登入：** Agent 設定頁直接連到連線中心的 Claude 訂閱區塊，登入入口統一放在連線中心。(#51)

### ⬆️ 升級注意事項

* 現有的一般帳號升級後會變成「可編輯全部」，能用的範圍跟升級前一樣。之後新建的帳號預設是「一般成員」，要另外開放專案給他。
* 媒體網址改成要登入才能讀取。從聊天軟體或 email 點開的媒體連結不會帶登入資訊，會看到 401，貼到網址列打開就可以。
* 反向代理（例如 nginx）跟 ArcReel 不在同一個容器時，請設定 `AUTH_COOKIE_SECURE=true`，或把代理的 IP 加進 `FORWARDED_ALLOW_IPS`，詳見部署文件。
* 專案 Agent 不能再自己儲存自訂端點。它會寫好、驗證好定義，再請你到「設定 → 自訂端點」匯入並儲存。

---

### 🌟 Highlights

* **Member permissions:** accounts are admins, editors of everything, or members. A project or a whole series can be opened to a member to edit or only to view. Tasks, usage, the trash and Agent session history show only projects you can access. (#53)
* **Media follows permissions:** project images and videos need a login and are visible only for projects you can access. Pages show them as before with nothing extra to do. (#58)
* **Workspace Agent:** without opening a project, ask the Agent to brainstorm topics, create projects and series, edit project names and descriptions, and tidy projects up. Actions such as moving a project to the trash ask you to confirm in chat first. Each conversation is visible only to the person who started it. (#56)
* **The Agent stays in its project:** the project Agent cannot reach other projects, create API keys, or change accounts or system settings. (#53)
* **More complete Traditional Chinese:** error messages, generation failure reasons and connection test results follow the interface language, with no Simplified Chinese mixed in. (#51)
* **Claude subscription sign-in moves to the connection center:** the Agent settings page links straight to the Claude subscription group there. (#51)

### ⬆️ Upgrade notes

* Existing user accounts become editors of everything, so nobody loses access. New accounts default to member and need projects opened to them.
* Media URLs now need a login. A media link opened from a chat app or email carries no login and shows 401; pasting it into the address bar works.
* If a reverse proxy such as nginx runs in a different container from ArcReel, set `AUTH_COOKIE_SECURE=true` or add the proxy's IP to `FORWARDED_ALLOW_IPS`. See the deployment docs.
* The project Agent can no longer save custom endpoints itself. It writes and validates the definition, then asks you to import and save it under Settings → Custom endpoints.


### ✨ 新功能

* **agent:** add series, project card and delete project tools for the workspace agent ([#39](https://github.com/HazelnutParadise/ArcReelStudio/issues/39), [#40](https://github.com/HazelnutParadise/ArcReelStudio/issues/40), [#41](https://github.com/HazelnutParadise/ArcReelStudio/issues/41)) ([a1741d1](https://github.com/HazelnutParadise/ArcReelStudio/commit/a1741d115fb80e74baf4043d0dbc3e2d146b332f))
* **agent:** run workspace agent sessions outside any project and confirm dangerous actions in chat ([#38](https://github.com/HazelnutParadise/ArcReelStudio/issues/38), [#41](https://github.com/HazelnutParadise/ArcReelStudio/issues/41)) ([01dcaf0](https://github.com/HazelnutParadise/ArcReelStudio/commit/01dcaf014d608749ce5157bc4c04e896bc26bf2b))
* **agent:** run workspace agent tools with the current sender's member permissions ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([d2255c5](https://github.com/HazelnutParadise/ArcReelStudio/commit/d2255c5a15afac0c799e6e257cfcddb13dd5c864))
* **agent:** workspace agent outside projects with confirmed actions and member permissions ([c89a78f](https://github.com/HazelnutParadise/ArcReelStudio/commit/c89a78f362eb41a046ae2bff7899cda12f73b63d))
* **auth:** keep the media cookie in sync with the stored session ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([ec93925](https://github.com/HazelnutParadise/ArcReelStudio/commit/ec93925f0dae04062a4a460c331e5ac7eaa69ae8))
* **auth:** require login and project permission to read media ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([a286e86](https://github.com/HazelnutParadise/ArcReelStudio/commit/a286e86e4c5cb7666489c67fb43cc63f44046909))
* **auth:** require login and project permission to read media ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([5921039](https://github.com/HazelnutParadise/ArcReelStudio/commit/592103989e97fc516e0863906a0e245e10d208b5))
* **connections:** deep-link a provider group in the connection center and use it from the Claude subscription section ([b4687cd](https://github.com/HazelnutParadise/ArcReelStudio/commit/b4687cddb0bfac2a640551e0ef482412fd5e60cc))
* **frontend:** add the workspace agent panel with confirmation cards, before and after changes and project handoff ([#42](https://github.com/HazelnutParadise/ArcReelStudio/issues/42)) ([4738da9](https://github.com/HazelnutParadise/ArcReelStudio/commit/4738da9e4944e37ee62dad4e0238dc05f75e243f))
* **members:** add admin endpoints for member roles and project or series grants ([#44](https://github.com/HazelnutParadise/ArcReelStudio/issues/44), [#49](https://github.com/HazelnutParadise/ArcReelStudio/issues/49)) ([a33fb32](https://github.com/HazelnutParadise/ArcReelStudio/commit/a33fb3208487b0bf9dd72e6d4d79faf0474abb77))
* **members:** add workspace roles, project and series grants with permission resolution ([#44](https://github.com/HazelnutParadise/ArcReelStudio/issues/44)) ([2c6dfdc](https://github.com/HazelnutParadise/ArcReelStudio/commit/2c6dfdcb9503dd6f6bf7abf621ff7dcd18abcd18))
* **members:** apply member permissions to the project Agent and remote MCP ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([03a5a31](https://github.com/HazelnutParadise/ArcReelStudio/commit/03a5a31c5e1876085fd8ffcc8dd97c4810dd1886))
* **members:** enforce project permissions on every project route, SSE and collaboration ([#45](https://github.com/HazelnutParadise/ArcReelStudio/issues/45)) ([ac9072c](https://github.com/HazelnutParadise/ArcReelStudio/commit/ac9072c583d9b3441b52fcf949a98355c442898c))
* **members:** filter tasks, usage, deleted projects and series by project permission ([#46](https://github.com/HazelnutParadise/ArcReelStudio/issues/46)) ([6a0f41e](https://github.com/HazelnutParadise/ArcReelStudio/commit/6a0f41e9fa80015f0ec67491f94a7f28b5e23e81))
* **members:** manage member roles and project grants in the web app ([#49](https://github.com/HazelnutParadise/ArcReelStudio/issues/49)) ([01cef2e](https://github.com/HazelnutParadise/ArcReelStudio/commit/01cef2eea0b69a66651023dbd673ee6ac7843bdc))
* **members:** per-project member permissions with workspace roles ([d5d0f64](https://github.com/HazelnutParadise/ArcReelStudio/commit/d5d0f644d6b2a28a404f9fbbb5d66358b9228f1c))
* **members:** restrict global settings to admins and shared content to editors ([#47](https://github.com/HazelnutParadise/ArcReelStudio/issues/47)) ([e35c964](https://github.com/HazelnutParadise/ArcReelStudio/commit/e35c9649c3696c498bc60071f84b95caa4429e87))


### 🐛 錯誤修正

* **agent-settings:** link the Claude subscription section to the connection center instead of an in-page login ([a3ee90d](https://github.com/HazelnutParadise/ArcReelStudio/commit/a3ee90d818621b5b54f82e4f26a974dc032d3a5a))
* **agent:** bind workspace tool permissions to the turn's sender and fail closed without one ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([4634ff6](https://github.com/HazelnutParadise/ArcReelStudio/commit/4634ff64dd846256458c8eaf4ef010990491c835))
* **agent:** make each workspace session private to the account that created it ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([b4291b2](https://github.com/HazelnutParadise/ArcReelStudio/commit/b4291b2174e4e011f76c92446ed13f1fa0ca4b38))
* **agent:** never run a confirmed action after the engine gave up on the tool call ([#41](https://github.com/HazelnutParadise/ArcReelStudio/issues/41)) ([10e7f01](https://github.com/HazelnutParadise/ArcReelStudio/commit/10e7f0130bc4021d297cf74feea1a9bbdb447e55))
* **auth:** retry the media cookie re-issue once before leaving the loading screen ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([700c005](https://github.com/HazelnutParadise/ArcReelStudio/commit/700c005ba5287af34e0364649a05bba5f0e5ff56))
* **auth:** trust X-Forwarded-Proto only through uvicorn's FORWARDED_ALLOW_IPS and add AUTH_COOKIE_SECURE ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([9a18996](https://github.com/HazelnutParadise/ArcReelStudio/commit/9a189962fba367761431509ec6f49973d079990b))
* **connections:** offer the sign-in when the linked provider has no connection and hide the link from members ([66a28a5](https://github.com/HazelnutParadise/ArcReelStudio/commit/66a28a51fb1933838e71efcd9ef97dae1d9b045f))
* **i18n:** decode nested app failures in one place for describe_error and str() ([dee2557](https://github.com/HazelnutParadise/ArcReelStudio/commit/dee25574aa84d2c502edc61bec7cd8a3b8b71769))
* **i18n:** describe app failures in the request language and guard router response details ([2d1de16](https://github.com/HazelnutParadise/ArcReelStudio/commit/2d1de16c077ae4b5160d1546379d8735ca59686a))
* **i18n:** localize app-authored task failure messages with failure codes and a guard test ([3ea0c88](https://github.com/HazelnutParadise/ArcReelStudio/commit/3ea0c8844c3f8066f00dbf6fa315ae3c96d78f05))
* **i18n:** localize auth errors, setting range errors, missing-credential failures and unit lists in backend responses ([a6d3b67](https://github.com/HazelnutParadise/ArcReelStudio/commit/a6d3b67c051a8fba0fd8d02e5c02239c66392837))
* **i18n:** replace hardcoded Simplified Chinese in the frontend with i18n resources and add a guard test ([4cad456](https://github.com/HazelnutParadise/ArcReelStudio/commit/4cad4564af9feb9f02b043497fca4819f2f061d0))
* link Claude sign-in to the connection center and localize hardcoded Simplified Chinese ([2295aac](https://github.com/HazelnutParadise/ArcReelStudio/commit/2295aacd61da4781b9a04b4dad3fdf96ab1669cb))
* **members:** confine the embedded Agent token to its session project and deny every other route by default ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([5c49d74](https://github.com/HazelnutParadise/ArcReelStudio/commit/5c49d74b65bbdf14590ac4b4d5580a7faf4c0b52))
* **members:** drop settings changes from non-native controls for view members ([#49](https://github.com/HazelnutParadise/ArcReelStudio/issues/49)) ([31f669f](https://github.com/HazelnutParadise/ArcReelStudio/commit/31f669f54dd2c61c87276309da1790dc3e661c44))
* **members:** guard async member grant loads against stale responses ([67bc6ee](https://github.com/HazelnutParadise/ArcReelStudio/commit/67bc6ee7e470792281ff7136407d856df40fc8f0))
* **members:** guard member grant loads against stale responses and simplify view-only layout ([f03ca47](https://github.com/HazelnutParadise/ArcReelStudio/commit/f03ca4722574de0cbfd275f3789ed7b691b60634))
* **members:** hand endpoint preview, trial and save back to the user when the embedded Agent adapts an endpoint ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([c2799c2](https://github.com/HazelnutParadise/ArcReelStudio/commit/c2799c257b7530a4d1053a7b0bfd507ce66d3fb2))
* **members:** hide invisible source projects on shared assets and unify public media 404s ([#46](https://github.com/HazelnutParadise/ArcReelStudio/issues/46)) ([5678814](https://github.com/HazelnutParadise/ArcReelStudio/commit/5678814de165b7d54aa47dd949bdfe1000f93722))
* **members:** hide the project next-step actions from view members ([#49](https://github.com/HazelnutParadise/ArcReelStudio/issues/49)) ([4ac4ab4](https://github.com/HazelnutParadise/ArcReelStudio/commit/4ac4ab4920171c37220cbf552a65049faa04f010))
* **members:** keep the project settings management tabs exhaustively typed ([fcab3b2](https://github.com/HazelnutParadise/ArcReelStudio/commit/fcab3b228d0ffcbf70fc00583a27acb5b3f16215))
* **members:** make project settings, sidebar and project cards read-only for view members and surface refused collab edits ([#49](https://github.com/HazelnutParadise/ArcReelStudio/issues/49)) ([74001be](https://github.com/HazelnutParadise/ArcReelStudio/commit/74001bed2a559f641508cc64540324e4e8220630))
* **members:** narrow stored grant values to the permission type ([#44](https://github.com/HazelnutParadise/ArcReelStudio/issues/44)) ([d0e8bcc](https://github.com/HazelnutParadise/ArcReelStudio/commit/d0e8bcc2c8785f02a545b8b3b166dcbf665f78b2))
* **members:** store project grants under the project directory name ([#44](https://github.com/HazelnutParadise/ArcReelStudio/issues/44)) ([e107d93](https://github.com/HazelnutParadise/ArcReelStudio/commit/e107d93d0f72101774973916c97341457e8cf52d))
* **perf:** sign the bench token for a real admin account and drop the obsolete v17 migration step ([#57](https://github.com/HazelnutParadise/ArcReelStudio/issues/57)) ([d3e0d06](https://github.com/HazelnutParadise/ArcReelStudio/commit/d3e0d06bf4bb49cb4e32015d05d088008b894875))
* **perf:** sign the bench token for a real admin account and drop the obsolete v17 step ([c95237f](https://github.com/HazelnutParadise/ArcReelStudio/commit/c95237fe3872a1dbdf8ee6cbff31a6754ba9f31e))
* **usage:** record workspace agent usage under its own key and label it in five locales ([#38](https://github.com/HazelnutParadise/ArcReelStudio/issues/38)) ([901df58](https://github.com/HazelnutParadise/ArcReelStudio/commit/901df58ec396392161cb04bfc5a0e1077c56c26a))
* **usage:** show workspace agent usage records only to the session owner ([#48](https://github.com/HazelnutParadise/ArcReelStudio/issues/48)) ([171db78](https://github.com/HazelnutParadise/ArcReelStudio/commit/171db782ab64c6a3a103b2449f092445958d0b4c))


### ♻️ 重構

* **frontend:** move workspace agent helpers out of component files ([#42](https://github.com/HazelnutParadise/ArcReelStudio/issues/42)) ([7be2508](https://github.com/HazelnutParadise/ArcReelStudio/commit/7be25082e9304e9f5dc536acc6743b11adaeb9a9))


### 📚 文件

* **agent:** record the workspace agent in an ADR, the glossary and the guides ([#37](https://github.com/HazelnutParadise/ArcReelStudio/issues/37)) ([472264c](https://github.com/HazelnutParadise/ArcReelStudio/commit/472264cce6ae0c0d86555c99d79276ea7f7c3b8b))
* **auth:** note cross-site logout and the 404 timing difference for media ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([2047d04](https://github.com/HazelnutParadise/ArcReelStudio/commit/2047d048337021457ae9ab926b2762079c93e802))
* **auth:** record the media cookie decision and drop the public-media caveats ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([89eff66](https://github.com/HazelnutParadise/ArcReelStudio/commit/89eff66e50facc69d5e1f0fb1476c3efe322c003))
* **auth:** renumber the media cookie ADR to 0138 after [#56](https://github.com/HazelnutParadise/ArcReelStudio/issues/56) took 0137 ([#52](https://github.com/HazelnutParadise/ArcReelStudio/issues/52)) ([4994343](https://github.com/HazelnutParadise/ArcReelStudio/commit/49943437f1580085b59844a37d4f4914d60d6cfa))

## 0.1.0 (2026-11-15)

ArcReelStudio 的第一個版本。它是 [ArcReel](https://github.com/ArcReel/ArcReel) 的 fork，以 ArcReel 0.35.0 為基礎，加上以下功能。

### 🌟 版本亮點

* **多人帳號：** 帳號分管理員與成員，管理員可以新增、停用成員和重設密碼，每個人用自己的帳號登入。(#2)
* **即時共編：** 多人可以同時編輯同一個專案，看得到誰在線上、誰改了什麼，專案設定、素材庫與 Agent 記憶也會即時同步。(#2, #4, #5)
* **連線中心：** 在同一處管理所有 API 金鑰與訂閱連線，每個模型設定可以指定要用哪一條連線。(#6)
* **用訂閱帳號生成：** 登入 Claude、ChatGPT、Grok 訂閱後，就能拿來生成文字與圖片，原本的 API 金鑰連線照常可用。(#7, #8)
* **更多 Agent 引擎：** Agent 除了 Claude，也能改用 Codex（ChatGPT 訂閱或 OpenAI API 金鑰）或 Grok（實驗性）。(#9, #10)
* **配樂與音效：** 可以用 AI 生成背景音樂與音效，剪輯時間線多了一條可以重疊的音效軌，成片與剪映草稿都會帶上。(#12, #13)
* **免版權素材庫：** 剪輯時可以直接挑選不需署名就能商用的音樂、音效與圖片，不花生成費用。(#14)
* **系列：** 把多個專案歸進同一個系列，共用世界觀、劇情設定與素材。(#16)
* **繁體中文：** 介面與 Agent 回覆支援台灣繁體中文用語。(#2, #30)
* **匯出不再中途卡住：** 專案裡有個別產物缺檔時照樣能匯出備份，並清楚列出哪些內容沒帶上、匯入後會看到什麼。(#25, #26)
* **Agent 不會用到主機上的登入：** Agent 只使用應用裡設定的連線，沒有連線時直接拒絕，不會悄悄用掉主機使用者本人的 Claude 登入與額度。(#29)
* **部署：** 預設時區改為台北，映像發佈在 GitHub Container Registry，可以連接既有的 PostgreSQL，並支援 GPU 影片編碼。(#2, #3)
* **官方服務預設關閉：** 使用者主動開啟前，不會向官方服務送出任何請求。(#24)

---

The first release of ArcReelStudio, a fork of [ArcReel](https://github.com/ArcReel/ArcReel) built on ArcReel 0.35.0.

### 🌟 Highlights

* **Multi-user accounts:** admins and members; admins can add or disable members and reset passwords, and everyone signs in with their own account. (#2)
* **Live co-editing:** several people can edit one project at once and see who is online and who changed what; project settings, the asset library and Agent memory sync live too. (#2, #4, #5)
* **Connection center:** manage every API key and subscription in one place, and pick which connection each model setting uses. (#6)
* **Generate with your subscriptions:** sign in Claude, ChatGPT and Grok subscriptions and use them for text and image generation; API key connections keep working. (#7, #8)
* **More Agent engines:** besides Claude, the Agent can run on Codex (ChatGPT subscription or OpenAI API key) or Grok (experimental). (#9, #10)
* **Music and sound effects:** generate background music and sound effects with AI; the edit timeline gains an overlapping sound effect track that goes into the final cut and the Jianying draft. (#12, #13)
* **Royalty-free library:** pick music, sound effects and images that need no attribution for commercial use, without generation costs. (#14)
* **Series:** group projects into a series that shares world and plot settings and assets. (#16)
* **Traditional Chinese:** the interface and the Agent speak Taiwan Traditional Chinese. (#2, #30)
* **Export keeps going:** a project with a few missing files still exports, and the export lists what it could not carry and what you will see after import. (#25, #26)
* **The Agent never uses the host's login:** the Agent uses only the connections set up in the app and refuses when there is none, instead of silently spending the host user's own Claude login. (#29)
* **Deployment:** Taipei as the default time zone, images on GitHub Container Registry, an existing PostgreSQL can be used, and GPU video encoding. (#2, #3)
* **Official service off by default:** nothing is sent to the official service until you turn it on. (#24)



### ✨ 新功能

* add multi-user accounts, live collaboration, Traditional Chinese and GPU encoding ([20ec6c9](https://github.com/HazelnutParadise/ArcReelStudio/commit/20ec6c9f68f10f2a763a5b3fa1e7f99a417fdb5f))
* add multi-user accounts, Traditional Chinese and GPU encoding ([bb4dce9](https://github.com/HazelnutParadise/ArcReelStudio/commit/bb4dce96026636c0c9806d8e0475a44455fccd96))
* **agent:** choose the Agent engine (Claude or Codex) in settings ([6abf135](https://github.com/HazelnutParadise/ArcReelStudio/commit/6abf13587d700b5440b70d5dd1a0f3011ad6299a))
* **agent:** choose the Grok engine in settings; docs ([65170a8](https://github.com/HazelnutParadise/ArcReelStudio/commit/65170a8c1f68221cb617ed85c6f277e66e402b7d))
* **agent:** Codex client that speaks the Claude SDK frame protocol ([35e40e6](https://github.com/HazelnutParadise/ArcReelStudio/commit/35e40e6ba9f9315a5356d4b956cca4ced9bcca27))
* **agent:** expose the ArcReel toolset to Codex as dynamic tools ([b351b67](https://github.com/HazelnutParadise/ArcReelStudio/commit/b351b6791475efdde385743a9fae66fa01085c85))
* **agent:** policy-checked file tools for the Codex engine ([7566b1f](https://github.com/HazelnutParadise/ArcReelStudio/commit/7566b1f43c299cd02fd7351045c3ac83d09d9982))
* **agent:** run Agent sessions on the Codex engine ([22b4c6b](https://github.com/HazelnutParadise/ArcReelStudio/commit/22b4c6bef7c82e32b77fbc3a49cd5c8b9b52a649))
* **agent:** run Agent sessions on the Grok engine through a local tool endpoint ([5d4852d](https://github.com/HazelnutParadise/ArcReelStudio/commit/5d4852da43aec95f403162dcc5c1774198854ef4))
* **agent:** run the Agent on Codex (ChatGPT subscription or OpenAI API key) ([b1c1cd6](https://github.com/HazelnutParadise/ArcReelStudio/commit/b1c1cd63f0cb08afc3a81cf7ec4d0f8d5896bf08))
* **agent:** run the Agent on Grok (subscription or xAI API key), experimental ([5d3be80](https://github.com/HazelnutParadise/ArcReelStudio/commit/5d3be8055b0e9c49f82a4eb900fe80810140a4ef))
* **agent:** sign in to a Claude subscription from the web and choose how the agent authenticates ([09fbcaf](https://github.com/HazelnutParadise/ArcReelStudio/commit/09fbcaf1ea46e088a9e8d5258ce1b886689bd365))
* **bgm:** register generated music in the BGM library with its origin ([9b7e3c4](https://github.com/HazelnutParadise/ArcReelStudio/commit/9b7e3c4c70c674136dacda4c71fb786721fb244d))
* **catalog:** audio models declare speech, music or sound effects; music model setting ([dc135db](https://github.com/HazelnutParadise/ArcReelStudio/commit/dc135dbffad05b7e3e6acd246801a81095cbbcbd))
* **collab:** live co-editing like a shared document ([58d3080](https://github.com/HazelnutParadise/ArcReelStudio/commit/58d308015a91584496a32b3d4b0126b01a994881))
* **collab:** live library asset sheet and memory file editor ([4039047](https://github.com/HazelnutParadise/ArcReelStudio/commit/4039047dfd0b9d94ad352f5419df3bf8208c86fd))
* **collab:** live library assets and agent memory files ([9d4a5e8](https://github.com/HazelnutParadise/ArcReelStudio/commit/9d4a5e8cb8090c827d0da5efdbae30139fc46d49))
* **collab:** live project settings page ([5421604](https://github.com/HazelnutParadise/ArcReelStudio/commit/542160499158effa54010c4a9487df703f8082a9))
* **collab:** live project settings, asset library and agent memory ([5d9a3bc](https://github.com/HazelnutParadise/ArcReelStudio/commit/5d9a3bc39cdf2b564f332c04f2deb9954536d77c))
* **collab:** project settings room shares the project PATCH rules ([61ca9a4](https://github.com/HazelnutParadise/ArcReelStudio/commit/61ca9a4993347107000e7c7c57ac968443e71213))
* **collab:** rooms for units outside projects, polled for outside changes ([82b0502](https://github.com/HazelnutParadise/ArcReelStudio/commit/82b0502a711cce2c81d84f0620d4f3a22530cd27))
* **collab:** show online members and guard concurrent shot edits ([465b9fa](https://github.com/HazelnutParadise/ArcReelStudio/commit/465b9fa0f6d2e1c3bb966d15b363bf499087d272))
* **config:** builtin provider defaults are recommendations only, and project schema v20 ([90cb5e2](https://github.com/HazelnutParadise/ArcReelStudio/commit/90cb5e211be415ca4e46d916cc3211ae54eced18))
* **config:** seed recommendations on a provider's first connection and offer recommendation changes ([049f544](https://github.com/HazelnutParadise/ArcReelStudio/commit/049f5449f7b8297fbb03d8d0bfbc3ea55f3cfb41))
* **config:** stop filling models from catalog recommendations and reject provider-only model values ([4f293d5](https://github.com/HazelnutParadise/ArcReelStudio/commit/4f293d569bf22f70033d320c607858d65a633a75))
* **connections:** pin a connection per model setting and add the connection center ([3400749](https://github.com/HazelnutParadise/ArcReelStudio/commit/3400749dc1bfac4a61ec86aabef378e40f044392))
* **connections:** pin a connection per model setting and add the connection center ([0312ffc](https://github.com/HazelnutParadise/ArcReelStudio/commit/0312ffcf5ebd29300aeff55c68f616a68416ee85))
* **connections:** pin a connection per model setting; record it on jobs and usage ([376ce1d](https://github.com/HazelnutParadise/ArcReelStudio/commit/376ce1d700bf8c7ebdd892ef1c8d45d5e2f977ab))
* **edit-timeline:** add an overlapping sound effect track with placement, readout and missing-sound check ([751048c](https://github.com/HazelnutParadise/ArcReelStudio/commit/751048c90e9f8cb80428f5805fa285c52c6ce3c0))
* **music:** generate BGM with AI (Lyria, Stable Audio, ElevenLabs) ([044628d](https://github.com/HazelnutParadise/ArcReelStudio/commit/044628da439d23a70db90bbe7d1f56d52bd3c0b0))
* **music:** generate_music Agent tool ([c851d4a](https://github.com/HazelnutParadise/ArcReelStudio/commit/c851d4ae31aef51978678872051afc345f9479c3))
* **music:** music backends (Lyria, Stable Audio, ElevenLabs), providers and catalog entries ([c125bac](https://github.com/HazelnutParadise/ArcReelStudio/commit/c125bac76a3596e0aaa58f343459c90a51f61e81))
* **music:** music generation task, queue routing and API route ([ba8cacc](https://github.com/HazelnutParadise/ArcReelStudio/commit/ba8cacce4676ae00a6fd0b94b1e7b1bfd576ed78))
* **music:** music model setting and generate-music dialog on the BGM track ([697a213](https://github.com/HazelnutParadise/ArcReelStudio/commit/697a213eeeec3bc944d8bc3060d686abfebbdcdb))
* **projects:** project schema v20 completes provider-only model fields with the recommendation ([c6b6d86](https://github.com/HazelnutParadise/ArcReelStudio/commit/c6b6d86d2c4aafd7629553eb1d5f582b42c267f9))
* **providers:** connect official providers directly and add international endpoints ([3f257eb](https://github.com/HazelnutParadise/ArcReelStudio/commit/3f257eb0c99facd8c98204730949a2067caf93a2))
* **series:** add series types and API methods to the frontend ([717da05](https://github.com/HazelnutParadise/ArcReelStudio/commit/717da05636ee3b06d726f5858948af41311614e3))
* **series:** add series with shared settings, member projects and shared library assets, and give the Agent the series setting ([38f4b87](https://github.com/HazelnutParadise/ArcReelStudio/commit/38f4b87aa8b2fb6eba650c45bb1ab5dddf78f622))
* **series:** group projects into series with shared settings and assets ([cc32b72](https://github.com/HazelnutParadise/ArcReelStudio/commit/cc32b725a7a77ed0ca5d525dc5e51adf218ef178))
* **series:** series page, lobby badge and series filter ([8bfbd3f](https://github.com/HazelnutParadise/ArcReelStudio/commit/8bfbd3fe8628e3019f763f4ff9b1087aadee53dd))
* **settings:** show recommendation changes beside the default models and badge recommended models ([b4cabed](https://github.com/HazelnutParadise/ArcReelStudio/commit/b4cabedcb3d541560150fe039e073899f40b7078))
* **sfx:** add a project-level sound effect library with peak normalization ([a5745ae](https://github.com/HazelnutParadise/ArcReelStudio/commit/a5745ae5c4ab0f1f4fd7d0f5944e8f8a8f8b1c93))
* **sfx:** add a sound effect library, an overlapping sound effect track and AI sound effect generation ([39fda8a](https://github.com/HazelnutParadise/ArcReelStudio/commit/39fda8a15b2aa18277097394819a1e68f1bc83a3))
* **sfx:** add list_sfx and generate_sfx Agent tools and sound effect guidance for the editing skill ([d217a23](https://github.com/HazelnutParadise/ArcReelStudio/commit/d217a237f3f142da9adc5d0f1c5565bbe63fd856))
* **sfx:** add the sound effect track, generate dialog and sound effect model card to the frontend ([dbf5a3a](https://github.com/HazelnutParadise/ArcReelStudio/commit/dbf5a3a0aec51fc2d5b608bef468e3e794a5576d))
* **sfx:** generate sound effects with ElevenLabs Sound Effects and Stable Audio, add upload/list/generate routes and the sound effect model setting ([4586ee6](https://github.com/HazelnutParadise/ArcReelStudio/commit/4586ee68b64aa60601be3c3a63e591a7bdd9c6f9))
* **sfx:** mix sound effects into final cuts and stack them onto CapCut draft tracks ([d5c4eeb](https://github.com/HazelnutParadise/ArcReelStudio/commit/d5c4eeb13b7b31893e1523ebaf9531dfdcf36068))
* **stock:** add an attribution-free stock library for music, sound effects and images ([ddf2d8c](https://github.com/HazelnutParadise/ArcReelStudio/commit/ddf2d8c1c541c9e71e3c65c4a772925765458fc5))
* **stock:** add search_stock_audio and import_stock_audio Agent tools and stock guidance for the editing skill ([1e7da51](https://github.com/HazelnutParadise/ArcReelStudio/commit/1e7da514a2b09a41f16067aa4dd0ad10a46e1204))
* **stock:** add stock source keys, search and image routes, and import stock music and sound effects into a project ([3cd8cdd](https://github.com/HazelnutParadise/ArcReelStudio/commit/3cd8cdde971cb427b23fe45841fb423a85b5a09c))
* **stock:** add the stock picker dialog to the BGM and SFX tracks and the asset card menu ([622a1c2](https://github.com/HazelnutParadise/ArcReelStudio/commit/622a1c2add701cf94b0b38e1d0696b337c851c27))
* **stock:** search Openverse, Pixabay, Pexels and Freesound for attribution-free media and download it safely ([fafe566](https://github.com/HazelnutParadise/ArcReelStudio/commit/fafe56628eb99e44e4e0c104e5063dab64e31f3c))
* **subscriptions:** device-code login drivers for ChatGPT (Codex app-server) and Grok CLI ([16d8c93](https://github.com/HazelnutParadise/ArcReelStudio/commit/16d8c93c5306a8f97932dc3893eb41ac9ecd5938))
* **subscriptions:** login service and routes, Agent reads Claude subscription connections, drop claude_subscriptions ([51ed4a9](https://github.com/HazelnutParadise/ArcReelStudio/commit/51ed4a92478c24d365476028f9fb689ff59f1437))
* **subscriptions:** one-shot Claude subscription turns through the Agent SDK ([c504e90](https://github.com/HazelnutParadise/ArcReelStudio/commit/c504e90cf8097202be786141c11371a5b4067a44))
* **subscriptions:** one-shot Codex turns for text, structured output and image generation ([bdbff02](https://github.com/HazelnutParadise/ArcReelStudio/commit/bdbff02b5163a374cfadca0266acfb310372c36f))
* **subscriptions:** one-shot Grok turns over ACP ([fc27153](https://github.com/HazelnutParadise/ArcReelStudio/commit/fc27153ee028bc7f1e8ded6cc782e57ab7a8bec0))
* **subscriptions:** register subscription providers with a fork-owned catalog overlay; concurrent Claude logins ([745928f](https://github.com/HazelnutParadise/ArcReelStudio/commit/745928fb1ac70b53a19ccf17d79a0370062fcb20))
* **subscriptions:** sign in Claude, ChatGPT and Grok subscriptions as connections ([2c86955](https://github.com/HazelnutParadise/ArcReelStudio/commit/2c86955742a21b74a07702344b8830fbb0005e48))
* **subscriptions:** sign-in UI in the connection center, provider page and Agent page; ship Codex CLI, fetch Grok CLI on demand ([f671f49](https://github.com/HazelnutParadise/ArcReelStudio/commit/f671f49c7da8fe55c0190c349c5de6af978772cd))
* **subscriptions:** text and image generation on Claude, ChatGPT and Grok subscriptions ([fd4f005](https://github.com/HazelnutParadise/ArcReelStudio/commit/fd4f005547603d9b770c79d1791dae00aa974793))
* **subscriptions:** text and image generation on Claude, ChatGPT and Grok subscriptions ([043b9b6](https://github.com/HazelnutParadise/ArcReelStudio/commit/043b9b6514290692c84a6502526f3f3f3b10db1e))


### 🐛 錯誤修正

* **agent:** don't return unexpected tool error details from the local endpoint ([3a84d5e](https://github.com/HazelnutParadise/ArcReelStudio/commit/3a84d5e92d4be9bdffb7a57ef0da069535b0366a))
* **agent:** keep Agent session files in the app's own config dir, blank inherited Claude/Anthropic env, drop the unused claude_data volume and refine the no-connection message ([6058adf](https://github.com/HazelnutParadise/ArcReelStudio/commit/6058adf8f16bc0199e1dc96e1ed176aa0f38a50c))
* **agent:** never fall back to the host's Claude login, refuse without a connection and check generation prerequisites ([4975d68](https://github.com/HazelnutParadise/ArcReelStudio/commit/4975d689d97c8cdb3baf9f72172e3d3d5d08fa76))
* **agent:** refuse to start without a connection, isolate the Claude CLI from the host login, hide internal tool details and check generation prerequisites before submitting ([52551aa](https://github.com/HazelnutParadise/ArcReelStudio/commit/52551aa37c7a368720152f6011d62e778147e15c))
* **archive:** export keeps going and says what it could not carry ([9faf486](https://github.com/HazelnutParadise/ArcReelStudio/commit/9faf4865e6e19d81e9ce722efed6f489fe13d829))
* **archive:** export keeps going when an artifact's state cannot be proven, rebuilds a missing selected snapshot and says what it could not carry ([cb526d5](https://github.com/HazelnutParadise/ArcReelStudio/commit/cb526d598f232b9ed4665d15f9214fd2d647439e))
* **archive:** follow-ups from the export review ([7e2ddd0](https://github.com/HazelnutParadise/ArcReelStudio/commit/7e2ddd0247b64feec226673ab955dcfa732b51f0))
* **archive:** handle directory and shared snapshots, show where an export stopped, keep media stale when a cleared input fed it and warn on every hop ([c985803](https://github.com/HazelnutParadise/ArcReelStudio/commit/c98580334206e51f8d12320ea022b0df175c7d76))
* **archive:** keep carried-as-stale media stale across repeated round trips, clear references from the validator's own walk and report disk-full, symlinked folders and malformed history ([d8ceed8](https://github.com/HazelnutParadise/ArcReelStudio/commit/d8ceed8cea12e0f6b1ca7a2435090088263b5382))
* **archive:** keep stale media stale across export, make exported archives importable, report unreadable data and stop stale media turning current ([bd523e0](https://github.com/HazelnutParadise/ArcReelStudio/commit/bd523e0ec52b596e500387ede6651ca878c45ca7))
* **archive:** never overwrite an archived snapshot on import, rebuild from the claim's own digest on export and let carried-as-stale videos keep their presentation ([6030ede](https://github.com/HazelnutParadise/ArcReelStudio/commit/6030edec9ea7b0f19aee9da0dedc4b3558d47300))
* **archive:** remove the export snapshot directory as soon as preparing it fails ([9c22961](https://github.com/HazelnutParadise/ArcReelStudio/commit/9c2296190b56136b270f82d6fdff99e1f20143ec))
* **archive:** stop on non-regular files instead of hanging, refuse case-only duplicate entries, announce unproven non-media claims on import ([a9d99b8](https://github.com/HazelnutParadise/ArcReelStudio/commit/a9d99b8a42d3ec777607411b80f12f271c6c6ba1))
* **auth:** reject API keys of disabled members on remote MCP ([ea03fc2](https://github.com/HazelnutParadise/ArcReelStudio/commit/ea03fc2dd4969f2a7a0a1eb330892604d1b1c501))
* **catalog:** drop the retired AI Studio Veo previews and list Gemini Omni as the AI Studio video model ([98461a2](https://github.com/HazelnutParadise/ArcReelStudio/commit/98461a227f389777c3002b22a01cfcf8dbcc8d02))
* **catalog:** replace the retired AI Studio Veo previews with Gemini Omni and point docs at ArcReelStudio ([2fac37f](https://github.com/HazelnutParadise/ArcReelStudio/commit/2fac37ff56643c92903a9da679e17fb9f432ce12))
* **collab:** compare with the stored value before writing back so an outside change is merged, not overwritten ([53f2c07](https://github.com/HazelnutParadise/ArcReelStudio/commit/53f2c077165691cb7387ed98171c2f1fb79c26dd))
* **collab:** follow styling rules for carets and pointers, room hook without effect state ([82e476e](https://github.com/HazelnutParadise/ArcReelStudio/commit/82e476ef95ce403845ef033db0ba4f497521be5d))
* **collab:** handle keys removed elsewhere, failed read-backs and equal outside writes, retry after giving up and bound global writes ([3b64d78](https://github.com/HazelnutParadise/ArcReelStudio/commit/3b64d78af65de5e3c25851e301c2eca0834976b4))
* **collab:** keep other members' carets in place as their text grows ([328864f](https://github.com/HazelnutParadise/ArcReelStudio/commit/328864f0995132560471033390d414dc4d030412))
* **collab:** never let a debounced write-back overwrite an outside change ([febcf80](https://github.com/HazelnutParadise/ArcReelStudio/commit/febcf80e5c568c5cd91cebc7ba21df8e7fe2a886))
* **collab:** re-check accounts on a timer, group new dependencies, tidy tests ([658ef35](https://github.com/HazelnutParadise/ArcReelStudio/commit/658ef3538634a7d14315a81dd4bd19e4233203a0))
* **collab:** recognise the hub's own writes by record instead of by timeout, advance the merge base on equal values and document the residual risks ([35f79c2](https://github.com/HazelnutParadise/ArcReelStudio/commit/35f79c21a8e1859aa76c167d0ac2a393afb7dc78))
* **collab:** treat a write record as landed only when all its values match, and write rooms back concurrently on shutdown ([646da88](https://github.com/HazelnutParadise/ArcReelStudio/commit/646da8865056d826cf4e473091d1900bf0752839))
* **config:** seed only still-empty defaults in one statement, name the missing default model in the auto-select label and store a locale-neutral failure code ([087dc0c](https://github.com/HazelnutParadise/ArcReelStudio/commit/087dc0c5c666c0fd3d64902087e99bb8f56a3035))
* **connections:** don't reject when the connection list fails to load ([e94b01f](https://github.com/HazelnutParadise/ArcReelStudio/commit/e94b01fe4fba9707b54768d2c418b6b6bbf1bf20))
* **e2e:** record the subscription section's requests, refresh changed baselines and simplify the section ([5987755](https://github.com/HazelnutParadise/ArcReelStudio/commit/5987755aaf08f13f1bc4b4db3e02f51061a008a4))
* **i18n:** use DaVinci and a natural Russian cel-animation term in style names ([1f1adb0](https://github.com/HazelnutParadise/ArcReelStudio/commit/1f1adb026e07ff2fdb43b7795edf726d10ab726e))
* keep the market depth check, password CLI and lint suppression working after the upgrade ([6a92e09](https://github.com/HazelnutParadise/ArcReelStudio/commit/6a92e0970e9c9f3f279dfea34b4591950c57b6b2))
* localise Vertex credential errors in trial runs and connection tests, keep quick recommendation switches quiet, and refresh the recorded fixtures ([3f13e56](https://github.com/HazelnutParadise/ArcReelStudio/commit/3f13e56945acaa34b4aee2872b39835458d0cc5d))
* make CI pass on Linux after the dependency upgrade ([28bfe3d](https://github.com/HazelnutParadise/ArcReelStudio/commit/28bfe3db448d00e04960eac76cdba537d30d5d8f))
* **music:** cleanup keys, labels, route source exemption and price vocabulary ([fc41433](https://github.com/HazelnutParadise/ArcReelStudio/commit/fc41433940fd307eb38e0b7ca03ac1c410b98e6b))
* **price-editor:** the output duration meter covers video and audio ([a6272aa](https://github.com/HazelnutParadise/ArcReelStudio/commit/a6272aa09f5ed46c2fcecef6ff809a3ff7fdcc29))
* **project:** also retire grid claims of a renumbered episode, recognise non-canonical sheet paths and keep a missing formal file unreported ([34972dc](https://github.com/HazelnutParadise/ArcReelStudio/commit/34972dc77bc2ac952807023c9defca3257e1c805))
* **project:** retire artifact claims left behind by id repair and asset dedupe, and report a video whose selected snapshot is missing on import ([6c760d9](https://github.com/HazelnutParadise/ArcReelStudio/commit/6c760d9d209cf582bfe9fbaa5e0fac177e74a2dd))
* **project:** retire artifact claims left behind by normalisation and report a video whose snapshot is missing on import ([46eb3f2](https://github.com/HazelnutParadise/ArcReelStudio/commit/46eb3f2e38a2a1488734f7e7273cd7fda76e4ae1))
* **project:** tell users to upgrade too-old projects upstream, leave refused projects untouched, reclaim timeline backups and drop unused parameters ([ac5ab7e](https://github.com/HazelnutParadise/ArcReelStudio/commit/ac5ab7e225a96b9103e4eb154e39c4de22db0b67))
* **stock:** keep member keys from the embedded Agent, pin downloads to checked addresses, cap transcode output and let members remove a key ([f767a1e](https://github.com/HazelnutParadise/ArcReelStudio/commit/f767a1e102d23863746e5894c6bc1df88b3eecfa))
* **stock:** offer Openverse for music only, transcode OGG and FLAC to MP3, let Freesound serve music, and identify the client to sources ([e7f2061](https://github.com/HazelnutParadise/ArcReelStudio/commit/e7f20611ec5629909e10afc0557dde5791c0f208))
* **subscriptions:** create credential files private from the start; rename duplicate test fixture ([d4c7c6a](https://github.com/HazelnutParadise/ArcReelStudio/commit/d4c7c6a898ad3a9911ea3700aff7a1c49d24f6a5))
* **subscriptions:** keep the sign-in dialog within the hook and layout rules ([b8889b9](https://github.com/HazelnutParadise/ArcReelStudio/commit/b8889b95990180e4a6054048d106e3fe6c310acf))
* **subscriptions:** report a finished sign-in where it is learned, not from an effect ([fccdb51](https://github.com/HazelnutParadise/ArcReelStudio/commit/fccdb517228db947e777e740f2dff11a67a226a5))
* **ux:** attribute remote edits only to the member who wrote new content, finish zh-TW wording and plain reference prompts ([ce1afe2](https://github.com/HazelnutParadise/ArcReelStudio/commit/ce1afe21c324d524845507345737b7db5c9511a9))
* **ux:** first-run usability fixes for pages and flows ([e29ea79](https://github.com/HazelnutParadise/ArcReelStudio/commit/e29ea794d040bdc58c267331687985e9fae8aea8))
* **ux:** keep page titles whole on narrow widths ([b81ce57](https://github.com/HazelnutParadise/ArcReelStudio/commit/b81ce574eadbb2c2fa69c3da62bffb817f9c5dbd))
* **ux:** localise prompt template slot descriptions ([ac5d9df](https://github.com/HazelnutParadise/ArcReelStudio/commit/ac5d9df453cf264279ab34a9816ecb82c96d3915))
* **ux:** only hide the dialogue parse error, place audio where it fits and say why placement or undo cannot happen ([9fb11ed](https://github.com/HazelnutParadise/ArcReelStudio/commit/9fb11ed1262ac34611a7e7e000a8863a283fbf79))
* **ux:** phone layouts, who-changed-this hints in live collaboration, fewer repeat notices, zh-TW wording fixes, plain terms and plurals ([aac22cc](https://github.com/HazelnutParadise/ArcReelStudio/commit/aac22cc2ff5969c4393a6f1c390feeb031015c43))
* **ux:** phone layouts, who-changed-this hints, zh-TW wording, plain terms and plurals ([9549d97](https://github.com/HazelnutParadise/ArcReelStudio/commit/9549d97c95f6d191ac77f52d1cf60cf99bfdaa79))
* **ux:** place uploaded audio on the timeline, show not-found pages, upload asset images from detail panels, undo deletes and other first-run fixes ([6e5d506](https://github.com/HazelnutParadise/ArcReelStudio/commit/6e5d506f744f02bf243e7d5c57d20001cf46390d))
* **ux:** show which stock sources need a key with per-source progress and cancel, add backend plurals and localise prompt template titles ([f6445dd](https://github.com/HazelnutParadise/ArcReelStudio/commit/f6445dda68b641d0ea1dbdb136261298a3b1ddf3))
* **ux:** stock search states, backend plurals, localised prompt templates and the 完整原文 term ([5e958d6](https://github.com/HazelnutParadise/ArcReelStudio/commit/5e958d65fded407c2acd39a76891a6dec48811a4))


### ♻️ 重構

* **audio:** drop the unused display-name helpers and point the architecture docs at the shared pipeline ([0fec9f1](https://github.com/HazelnutParadise/ArcReelStudio/commit/0fec9f19f52479d934881081b036fb5db45ed9d0))
* **audio:** share one registration pipeline and library reader between BGM and sound effects ([973dc79](https://github.com/HazelnutParadise/ArcReelStudio/commit/973dc79c60a46467d9d3e3a95f1a519aceaefa75))
* **collab:** split live edit-unit hook, move non-component exports, smaller asset editor ([f468081](https://github.com/HazelnutParadise/ArcReelStudio/commit/f468081c439f8af02fdad10efd60ff915b465409))
* **copy:** rename 整本源文 to 完整原文 everywhere people read it and keep the old term out of UI copy ([dabeccf](https://github.com/HazelnutParadise/ArcReelStudio/commit/dabeccf82975a3cd6b5dfc36e997d8f910d4c039))
* **db:** replace the 87 alembic revisions with one baseline ([67e6e5e](https://github.com/HazelnutParadise/ArcReelStudio/commit/67e6e5ebcbb028b3a2d06a718844bd93e3eeb644))
* **db:** squash the 87 alembic revisions into one baseline ([eaa3eb1](https://github.com/HazelnutParadise/ArcReelStudio/commit/eaa3eb17a2ff3902a41b9344b9183a9aa3a8a9d9))
* drop compatibility code for installs this fork never had ([2cc476f](https://github.com/HazelnutParadise/ArcReelStudio/commit/2cc476fa3c3b8ab326251a77b837b29679eda791))
* drop compatibility code for installs this fork never had (old data-root layout, sqlite file name, log dir, json config) and unused default-model helpers ([7021d2b](https://github.com/HazelnutParadise/ArcReelStudio/commit/7021d2b008dca1bcf4ac68acd9436ed0764b8320))
* **edit-unit:** move the saved-source adoption rule into a pure helper ([b6ea015](https://github.com/HazelnutParadise/ArcReelStudio/commit/b6ea015585cb9788a74a6ed48cf963b93a3b1f91))
* **edit:** one generate dialog for music and sound effects, and one track action button ([9dde980](https://github.com/HazelnutParadise/ArcReelStudio/commit/9dde9806faf889daaf44ffa7cabd275cd2fd74b1))
* **edit:** share the prompt, duration and name fields between the music and sound effect dialogs ([057437d](https://github.com/HazelnutParadise/ArcReelStudio/commit/057437dac679341e94b3caac7faba01d58874dae))
* **project:** support only schema 19 and 20 and drop the older migration steps ([08ba054](https://github.com/HazelnutParadise/ArcReelStudio/commit/08ba054638749581e7ed8a1b13dc94f98dddae62))
* **project:** support only schema 19 and 20, refuse older projects and drop the v0-v18 steps with the code that served them ([b68ad19](https://github.com/HazelnutParadise/ArcReelStudio/commit/b68ad19aaf0d697864f0d9ee3f6d64f703a755b0))
* remove the remaining upstream-install leftovers (ARCREEL_LOG_DIR notice, logs-is-a-project guard, one-off migration scripts) and name the vertex credentials module for what it holds ([fb1a6c6](https://github.com/HazelnutParadise/ArcReelStudio/commit/fb1a6c62e582f506a398d1103bb02101cc2dcf5e))
* **settings:** map settings sections to components with a lookup table ([bcc220c](https://github.com/HazelnutParadise/ArcReelStudio/commit/bcc220c2eb274dba8b37a562a659bd50ff675c3c))
* **settings:** share the model, connection and lifecycle fields across the audio, music and sound effect channels ([a6e9ee9](https://github.com/HazelnutParadise/ArcReelStudio/commit/a6e9ee98775f9b4cf543a38893aa0f542b92f3ea))
* share the audio library pipeline and generate dialog, and steady the cancellation tests ([37cf5c3](https://github.com/HazelnutParadise/ArcReelStudio/commit/37cf5c333b47a2e08422178c17ff4fa5cd954052))
* **stock:** move the stock image dialog out of the asset card and give the key link visible text ([a3f5278](https://github.com/HazelnutParadise/ArcReelStudio/commit/a3f52789fb8703b48bfacfc8ee5d565423267658))


### 📚 文件

* **adr:** builtin provider defaults are recommendations only ([481b396](https://github.com/HazelnutParadise/ArcReelStudio/commit/481b396fc3874902f383a58ad72a114f8a64cc9a))
* **agent:** the Codex engine ([8a1dfcb](https://github.com/HazelnutParadise/ArcReelStudio/commit/8a1dfcb726f91d28e8af8861d9fc0a0c27b6f406))
* **collab:** ADR and deployment notes for live co-editing ([2e8d242](https://github.com/HazelnutParadise/ArcReelStudio/commit/2e8d242e0fbdb1ca6f626794d119db2e70623a0a))
* **collab:** live settings, library and memory; split unit registries ([86c4cb9](https://github.com/HazelnutParadise/ArcReelStudio/commit/86c4cb9f1395c896dce56983d0a72e4eda58875e))
* **config:** correct the custom-provider and unsupported-media wording and two stale docstrings ([eacb0ba](https://github.com/HazelnutParadise/ArcReelStudio/commit/eacb0ba3e7852c9318881cdd534070434fff3105))
* **config:** document recommended models, the v19 to v20 step and the revised ADR 0099 ([2bfd8db](https://github.com/HazelnutParadise/ArcReelStudio/commit/2bfd8dbd5ea8b4f17b0040807912322df0737c8c))
* **db:** give the real reasons the baseline is hand-patched and quote the real startup error ([0d5eca1](https://github.com/HazelnutParadise/ArcReelStudio/commit/0d5eca14d46df3893d28f829ded3bdf96fd79214))
* **db:** say a database from upstream or an early build cannot be upgraded ([32be3c3](https://github.com/HazelnutParadise/ArcReelStudio/commit/32be3c3f62f86280a070ac6da4ec0f87ead01c37))
* **music:** ADR 0126, glossary and music providers guide ([acbcf9d](https://github.com/HazelnutParadise/ArcReelStudio/commit/acbcf9d8fbaa8e98406b6367f860c4ab0075f85b))
* point links at ArcReelStudio and describe Gemini Omni as the AI Studio video model ([dfbfe41](https://github.com/HazelnutParadise/ArcReelStudio/commit/dfbfe411027f5bb5de1cb987e764c5537d3c6de7))
* **readme:** switch README to Traditional Chinese and drop upstream-only sections ([#1](https://github.com/HazelnutParadise/ArcReelStudio/issues/1)) ([3d26fa1](https://github.com/HazelnutParadise/ArcReelStudio/commit/3d26fa13433746ee9345d7fec717977db7019d93))
* **readme:** use the ArcReelStudio name and list differences from upstream ArcReel ([ac7cf3d](https://github.com/HazelnutParadise/ArcReelStudio/commit/ac7cf3d4880b2a66eadca6b44f105a494c0e9707))
* **readme:** use the ArcReelStudio name and list differences from upstream ArcReel ([1ba60ff](https://github.com/HazelnutParadise/ArcReelStudio/commit/1ba60ff8471b55f0906f7246019ed392444ba544))
* **series:** record the series decision and document series in the workflows guide ([3a7a4e3](https://github.com/HazelnutParadise/ArcReelStudio/commit/3a7a4e391971490c6f8821a5d7367e236f048aa5))
* **sfx:** record the sound effect track decision and document sound effect generation ([e52b192](https://github.com/HazelnutParadise/ArcReelStudio/commit/e52b1923bc95ebb53540705a80e9d5d65eb72348))
* **stock:** record the stock library decision and document the stock library ([1d1afdf](https://github.com/HazelnutParadise/ArcReelStudio/commit/1d1afdf432a736d8447c5cf1cb55a8308787d1be))
* **subscriptions:** subscription accounts guide and ADR 0123; polish the sign-in dialog ([123fddc](https://github.com/HazelnutParadise/ArcReelStudio/commit/123fddc855a779ba20d77aaa013bbdef2404950b))
* **subscriptions:** where subscription accounts can be used ([c633458](https://github.com/HazelnutParadise/ArcReelStudio/commit/c6334588b86f2303e9794a25f0cb5bf28c63a986))

> ArcReelStudio 是 [ArcReel](https://github.com/ArcReel/ArcReel) 的 fork，版本號從 0.1.0 重新起算。fork 之前的歷史（ArcReel 0.35.0 以前）保留在 [docs/history/upstream-changelog.md](docs/history/upstream-changelog.md)。
>
> ArcReelStudio is a fork of [ArcReel](https://github.com/ArcReel/ArcReel); its version numbers restart at 0.1.0. The history before the fork (ArcReel up to 0.35.0) is kept in [docs/history/upstream-changelog.md](docs/history/upstream-changelog.md).
