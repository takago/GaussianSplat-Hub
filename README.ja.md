# GaussianSplat-Hub v0.7.7

既存のホスト証明書・CAをTLS通信に利用でき，新規環境ではコンテンツ署名鍵なしで運用できます．既存の署名設定と署名付き作品は維持します．生成モデル情報の永続化とREST API v1も維持します．MCPもRESTと同じHTTPSとAPIキー（`GS_API_KEY`）を使用し，正規ホストを明示して許可します．更新時は既存の稼働設定と署名設定を維持し，レビュー済みv0.7.7の管理スクリプトを使用してください．[TLS・鍵管理](docs/TLS.md)，[API仕様](docs/API.md)，[リリース試験](docs/RELEASE-CHECK.md)を参照してください．

[English](README.md) | [API仕様](docs/API.md) | [MCP](docs/MCP.md) | [導入・運用](docs/DEPLOYMENT.md)

**3D Gaussian Splatting（3DGS）の生成・管理・配信を一つにまとめたサーバです．**
画像やテキストから3D作品を作り，ブラウザで確認し，XRアプリやAIエージェントから利用できます．金沢工業大学 鷹合研究室が開発しています．旧名称はGaussianSplat-Serverです．

**v0.7.7の追加機能：** [Idol向けプロンプトリファイン](docs/AI-SERVICES.md#idol-oriented-prompt-refinement-v076)．Hub LLMで頭身・顔の解像度・構図を判断し，単一画像からの3DGS生成に適した画像生成指示を作成します．Hub LLMを割り当てるとText-to-Object／Sceneで既定有効になり，WebUI・APIで明示的に無効化できます．

## 何ができる？

| やりたいこと | 利用方法 |
|---|---|
| 3Dモデルを保存・検索・閲覧する | WebUI，内蔵3D Viewer |
| 写真から立体物や風景を作る | Idol / UniSHARP（任意の生成サービス） |
| テキストから物体・全天球風景を作る | 外部OpenAI互換画像生成API → Idol / UniSHARP |
| テキストから魔法陣・立体アートを作る | GaussianArt（任意の生成サービス） |
| Unity，StereoKit，Python等から操作する | REST API / OpenAPI，言語別サンプル |
| LLM・画像生成を単体で試す | AI Test（作品登録なし） |
| AIに検索・生成を指示させる | 内蔵MCP（任意で有効化） |
| サーバの更新やバックアップを行う | `manage.sh` |

SPZとGaussian GLB（対応するアニメーションを含む）を扱います．PLY / SPLATも公式SPZエンコーダで変換できます．配信にはSHA-256とオプションのES256署名を使用します．Hub自体はCPUで動作します．生成用GPUは必要に応じて別ホストに設置できます．

```mermaid
flowchart TD
    A[Webブラウザ] --> H[GaussianSplat-Hub]
    B[XR・外部アプリ / REST] --> H
    C[AI / MCP] --> H
    H --> D[(作品・ジョブ・署名鍵)]
    H --> I[Idol / GPU]
    H --> U[UniSHARP / GPU]
    H --> G[GaussianArt / CPU]
    H --> AI[外部画像生成 / LLM API]
```


## 1．最短で使う（Linux + Docker）

Linux，Git，Python 3.11以降，Docker Engine，Docker Compose v2.24.4以降（または互換の新しい版）を用意します．Dockerを実行できるユーザで以下を実行します．

```bash
git clone --branch v0.7.7 https://github.com/takago/GaussianSplat-Hub.git
cd GaussianSplat-Hub
bash setup.sh server --port 8000
bash manage.sh status
```

初回はViewerとSPZエンコーダを含むイメージをビルドします．GPUは不要です．

1. ブラウザで **http://127.0.0.1:8000/** を開く．
2. `.env` に生成された `GS_API_KEY` を入力し，「接続」を押す（キーは公開しない）．
3. ContentsでSPZまたはGLBを選び，Scene（風景）またはObject（物体）として登録する．
4. 登録済み作品を検索し，「閲覧」で3D表示する．

サーバが別ホストならSSHトンネルを利用できます．例えば `ssh -N -L 8000:127.0.0.1:8000 USER@HOST` をクライアント側で実行し，同じURLを開きます．既定の公開先はlocalhostです．ネットワーク公開にはアクセス制限と信頼できるHTTPSを使用してください．

LAN・VPN運用でも信頼できるHTTPSを推奨します．Caddy（推奨）やNginxでTLS終端を行い，HubはループバックのHTTPで動作させます．TLS秘密鍵はHubに渡しません．外部サービス接続用のCAバンドルのみ任意のComposeオーバーレイで読み取り専用マウントできます．新規環境は `GS_SIGNING=auto`（鍵なしなら未署名）です．GS-DotNet v0.2.6のUnity版を利用する既存環境では署名を有効のまま維持してください．詳細は[TLS設定と移行手順](docs/TLS.md)をご覧ください．

## 2．作品を生成する（任意）

必要な生成サービスだけ追加してください．同じホストにHubを導入する場合は `--local` で内部ネットワークと自動登録を使用できます．既に上記で単独Hubを導入した場合は，まず[同一ホスト構成の設定](docs/DEPLOYMENT.md#same-host--同一ホスト)を確認してください．

```bash
# 新規の同一ホスト構成（必要なものだけ導入）
bash setup.sh server gaussianart --local
bash setup.sh idol --local --accept-idol-licenses
bash setup.sh unisharp --local --accept-unisharp-nc
```

| サービス | 入力 → 出力 | 必要な環境・条件 |
|---|---|---|
| [Idol](docs/IDOL.md) | 写真 → Object / SPZ | NVIDIA GPU，モデルライセンスの確認 |
| [UniSHARP](docs/UNISHARP.md) | 写真・パノラマ → Scene / SPZ | NVIDIA GPU，非商用条件 |
| [GaussianArt](docs/GAUSSIANART.md) | テキスト → SPZ / アニメーションGLB | CPU，自由生成にはLLM接続，定型魔法陣はLLM不要 |

ライセンスを確認・承諾した場合だけ `--accept-*` を指定します．複数GPUサービス間でVRAMは自動調整されません．別ホストの生成サービスはWebUIの「3DGS生成サービス」にURLと専用キーを一度登録します．Generateでモデルを選び，Jobsで進捗を確認します．生成結果は検証後，自動登録されます．

### テキストから3D作品を作る（Text-to-3DGS）

例えば「おいしそうな醤油ラーメン」を3D化する手順です．

1. **3DGS生成サービス**でIdolが利用可能であることを確認します．
2. **外部AIサービス**でOpenAI互換の画像生成APIを登録します．Base URL（`/v1`まで），モデルID，APIキー（必要な場合），画像サイズを設定し，Object用画像生成に割り当てます．LLMによるプロンプト補助を使う場合は，LLMも登録してHub用に割り当てます．
3. **AI Test**でLLM・画像生成を単体で試し，続いてText-to-3DGSを選択します．Idol，作品名，プロンプトを指定し，生成・登録を実行します．中間画像，ジョブの進捗，完成作品を確認できます．単体試験は作品を登録しません．3DGSまで生成する場合は登録します．

Sceneの生成には正距円筒図法（ERP）の全天球画像を生成できる外部サービスとUniSHARPが必要です．単なる2:1の画像では全天球画像であることを保証できません．Sceneの連携枠組みは模擬APIで検証済みですが，実モデルによる品質確認は別途必要です．未設定の用途は無効になります．外部モデルの重みは同梱しません．

Generateではファイル選択，画像貼り付け（Ctrl+V / ⌘V），Webカメラ撮影（HTTPSまたはlocalhost），テキスト入力を選べます．画像はプレビュー後，生成時に送信します．

外部AIサービスの設定は登録後も編集できます．LLMの推論強度をautoにすると`reasoning_effort`を送信しません．TLS証明書検証は既定で有効です．検証無効化より信頼済みCAの設定を推奨します．モデル照会は推論を行いませんが，接続テストやAI Testでは外部サービス側の利用料金が発生する場合があります（画面に注意書きを表示）．

GaussianArtにも登録済みLLMを使う場合は，用途を割り当て，ジョブ完了後に `bash manage.sh sync-ai gaussianart --ack-stop` で明示的に同期します．管理対象のGaussianArt v0.1.6ではTLS証明書検証設定（既定は有効）も同期します．同期前にArtを個別更新してください．詳細は[外部AIサービスの設定とAPI](docs/AI-SERVICES.md)をご覧ください．

## 3．プログラムから利用する（REST API）

専用SDKは不要です．標準的なHTTPクライアントから利用できます．`/docs` にSwagger UI，`/openapi.json` にOpenAPI仕様があります．認証キーを環境変数に設定します．以下はBashとcurlを使う例です．

```bash
export GS_HUB_URL=http://127.0.0.1:8000
read -rsp 'Hub API key: ' GS_API_KEY; echo
export GS_API_KEY
bash examples/curl/hub.sh list objects
python3 examples/python/hub.py list scenes
```

| 言語 | サンプル |
|---|---|
| Shell / curl | [hub.sh](examples/curl/hub.sh) |
| Python | [hub.py](examples/python/hub.py) |
| C# / .NET | [Program.cs](examples/csharp/Program.cs) |
| JavaScript / Node.js | [hub.mjs](examples/javascript/hub.mjs) |
| C++ / libcurl | [hub.cpp](examples/cpp/hub.cpp) |

[全サンプルの使い方](examples/README.md)には，生成依頼，ジョブ確認，作品取得・SHA-256検証の方法があります（C++はJSON操作まで）．[REST API仕様](docs/API.md)も参照してください．公開アプリに管理用キーを埋め込まないでください．XRでの描画には[GaussianSplat-DotNet](https://github.com/takago/GaussianSplat-DotNet)を利用できます．

## 4．AIから利用する（内蔵MCP）

MCPはHubと同じポートの `/mcp` を使用します．別コンテナは不要です．既定は無効です．全クライアントの書き込みを止め，ジョブを完了してから管理者が有効化します．

```bash
bash manage.sh config-mcp server --mcp-mode read --ack-stop
```

MCP専用キーは廃止し，既存の `GS_API_KEY` を使用します．クライアントは `Authorization: Bearer <Hub APIキー>` を使用します．RESTの管理権限を持つキーなので信頼できるクライアントだけに配布してください．v0.7.4から更新すると旧MCPキーは直ちに無効になり，同じモードの設定コマンドを再実行すると現用オーバーレイから旧キーが除去されます（バックアップには旧設定が残ります）．CaddyによるLAN／VPN内HTTPSで利用する場合は，証明書SANに合う接続先のHost（非標準ポートを含む）を許可します．

```bash
bash manage.sh config-mcp server --mcp-mode read --mcp-hosts michael.example.edu:37750 --ack-stop
```

クライアントは `https://michael.example.edu:37750/mcp` に接続します．CA検証は有効のままとします．従来のローカルHTTP・SSHトンネルも利用できます．

```bash
python3 -m venv .mcp-venv
.mcp-venv/bin/python -m pip install -r requirements-mcp.txt
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:8000/mcp hub_info
```

読み取り試験の後，必要な場合のみ `--mcp-mode generate` に変更します．`off` で無効化できます．いずれも同じ管理コマンドと `--ack-stop` を使います．プライベート運用向けであり，OAuthや利用者別権限管理はありません．[MCP接続・生成サンプル・セキュリティ](docs/MCP.md)

## 5．運用管理

| 操作 | コマンド |
|---|---|
| 稼働状態・バージョン | `bash manage.sh status` / `bash manage.sh version` |
| ログ | `bash manage.sh logs server` |
| 停止・起動 | `bash manage.sh stop server` / `bash manage.sh start server` |
| 更新確認 | `bash manage.sh check-update` |
| 更新計画 | `bash manage.sh update server --target v0.7.7` |
| バックアップ | `bash manage.sh backup server --ack-stop` |
| 復旧計画 | `bash manage.sh rollback server` |

更新・設定変更前に全クライアントの書き込み・生成・編集を止め，ジョブとリモート後処理を完了してください．`--ack-stop` は書き込みを遮断する機能ではありません．更新・ロールバックの実行は `--apply --ack-stop` が必要です．対象サービス以外のコンテナや永続データを変更しない設計です．管理対象環境では直接 `docker compose up` を実行せず `manage.sh` を使用します．バックアップを安全な別ホストにも保管してください．

- [導入・設定](docs/DEPLOYMENT.md) / [更新・復旧](docs/MAINTENANCE.md) / [バックアップ・復元](docs/BACKUP-RESTORE.md)
- [セキュリティ](docs/SECURITY.md) / [ネイティブ起動・開発・試験](docs/DEVELOPMENT.md)
- [リリースノート](RELEASE_NOTES.md) / [公開前の確認項目](docs/RELEASE-CHECK.md)

## 開発者向け：リリース準備

開発用のチェックアウトで `bash publish.sh doctor`，`bash publish.sh bootstrap`，`bash publish.sh prepare` の順に実行します．ここまでの操作では公開しません．依存関係，実機確認，公開手順は[リリース確認手順](docs/RELEASE-CHECK.md)を参照してください．

## ライセンス・引用

Hub本体は[MITライセンス](LICENSE)です．生成モデルや第三者ライブラリは各自のライセンスに従ってください．[Third-party notices](THIRD-PARTY-NOTICES.md)を参照してください．研究利用では[CITATION.cff](CITATION.cff)を使い，使用したバージョンと上流モデルも明記してください．
