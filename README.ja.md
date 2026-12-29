# GaussianSplat-Hub v0.6.0-dev1

**v0.6.0-dev1（開発版）**：REST APIのOpenAPI仕様を整備し，curl・Python・C#・JavaScript・C++の[サンプル](examples/README.md)と，独立した[MCPアダプター](docs/MCP.md)を追加しました．既存のREST API，DB，生成処理，4サービスのDocker構成は変更していません．MCP SDKと実機通信の確認は未完了です．専用のC# SDKは追加しません．



SPZ・Gaussian GLBの登録，蓄積，検索，署名付き配信を行うCPUベースのサーバです．GaussianSplat-DotNet v0.1.9をモデル形式の互換性基準とし，v0.2.2のViewerと連携します．

> v0.5.1-preview1は運用管理機能を改良したソース公開プレビュー版です．v0.5.1-dev1ではmichael上でバックアップ，Hub単独更新，旧イメージへの復帰，ポート・認証API・他の生成サービスの維持を確認しました．生成サービス自体の個別更新，障害時の自動復旧，隔離ボリューム復元は実機未検証です．

## 既存環境の保守・更新

```bash
bash manage.sh version
bash manage.sh check-update --include-preview
bash manage.sh update server --target v0.5.1-preview1  # 計画表示のみ
bash manage.sh backup server --ack-stop  # 全クライアントの書き込み停止後
```

詳細は[運用管理](docs/MAINTENANCE.md)と[バックアップ・復元](docs/BACKUP-RESTORE.md)を参照してください．個別更新は対象サービスだけを再作成し，既存プロジェクト・ボリューム・設定を維持します．適用・復旧には明示的な承認が必要で，本番データを自動上書きしません．本プレビュー版での自動更新は同一ホスト管理のHub・Idol・UniSHARPに限定します．独立したGaussianArtは上流リビジョンが同じなら再ビルドしません．

削除対象は `bash manage.sh uninstall all --dry-run` で確認し，`bash manage.sh uninstall all --ack-stop` で対象のDockerリソースを削除できます．`--purge-data` を明示しない限り作品・モデルの永続ボリュームは保持します．[アンインストールの詳細](docs/DEPLOYMENT.md#uninstall--アンインストール)．

## ポート変更とLLM設定

`bash setup.sh server --port 8080` でポートを指定できます．使用中の場合は対話式で空きポートを提案し，`--auto-port` で自動選択も可能です．新規の `--local` 生成サービスはホスト側ポートを公開しません．既存コンテナの変更は `bash manage.sh port server --port 8081 --ack-stop` ，`bash manage.sh bind server --bind 0.0.0.0 --ack-stop` または `bash manage.sh hide idol --ack-stop` で明示的に行います．データ・キーは維持されますが，コンテナ再作成前にジョブを終了してください．

リモート利用はWebUIを基本とし，既存REST APIはアプリ連携・将来のMCP用として維持します．専用CUIクライアントは削除しました．GaussianArtの初回対話式セットアップではLLMを設定できます．変更は `bash manage.sh config gaussianart`，稼働中のLLM試験は `bash manage.sh test-llm gaussianart` を生成ホスト上で実行します．[導入・運用ガイド](docs/DEPLOYMENT.md#gaussianart-llm-configuration) を参照してください．

## Docker自動セットアップ

旧名称はGaussianSplat-Serverです．Linux，Python 3.11以降，Docker Engine，Compose v2を用意し，レビュー済みのチェックアウトで実行します．

```bash
bash setup.sh server
bash setup.sh idol --accept-idol-licenses
bash setup.sh unisharp --accept-unisharp-nc
bash setup.sh gaussianart
bash manage.sh status
```

各生成モデルのライセンスを確認してから承諾フラグを付けてください．必要なサービスだけ選択できます．新規の同一ホスト構成なら `bash setup.sh server gaussianart --local` で内部ネットワークと自動登録を利用できます．後から `bash setup.sh idol --local` などで追加した場合も，同じチェックアウトで稼働中のHubに自動登録します．GPU試験は生成サービス自身のイメージを使い，試験専用イメージを取得しません．分散構成は初回に `--bind <ホストのIPv4>` を指定し，HTTPSとアクセス制限を設けてWebUIで各サービスを一度登録します．既存設定とボリュームを維持し，ネイティブデータの移行は手動です．詳細は [導入・運用ガイド](docs/DEPLOYMENT.md) を参照してください．幅広いGPU環境での互換性・性能評価は今後の課題です．

## Docker Compose（手動導入）

LinuxでDocker EngineとComposeプラグインを用意してください．

```bash
bash tools/init-env.sh
docker compose up -d --build
docker compose logs -f server
```

ブラウザで `http://localhost:8000/` を開き，`.env` 内の `GS_API_KEY` を入力して接続します．モデルファイルを選び，SceneまたはObjectとして登録します．登録済みモデルの検索，ダウンロード，削除，任意のサムネイルとINRIAカメラJSONの保存ができます．`/docs` はSwagger UIです．

初回ビルドにはパッケージ取得と公式SPZソースのコンパイルが必要です．自動セットアップによるDocker動作はdev6で確認済みです．GPU不要です．

停止は `docker compose down`．`docker compose down -v` は永続データを削除するため，通常は使用しないでください．データベース，配信ファイル，署名秘密鍵は同じ永続ボリュームに置かれます．バックアップはサーバ停止中にボリューム全体を取得してください．

## Linuxで直接起動（推奨）

Python 3.12または3.13を使用します．Web ViewerのビルドにはNode.js 22以降とnpmが必要です（実行時は不要）．既存の `~/spz-reference-venv` がPython 3.12以降で，固定リビジョンのSPZを導入済みならその環境も利用できますが，専用venvを推奨します．

```bash
sudo apt install python3-venv libzstd1 git build-essential cmake zlib1g-dev libzstd-dev
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# PLY/SPLAT変換が必要な場合のみ：
# python -m pip install -r requirements-convert.txt
(cd web-viewer && npm ci --ignore-scripts --no-audit --no-fund)
python web-viewer/install.py
bash tools/init-env.sh
set -a; source .env; set +a
make run PYTHON=python
```

Web画面は `http://localhost:8000/`．ローカル実行時のデータは `data/` に保存されます．`GS_DATA_DIR` で変更できます．

## LANからの接続と認証

既定はlocalhost限定・全API認証必須・配信署名ONです．Dockerで別端末へ公開する場合は `.env` の `GS_BIND` をLAN側のIPに変更し（ネイティブ起動ではuvicornの `--host` を別途指定），ファイアウォールとTLSリバースプロキシを設定してください．本構成はTLS終端を含みません．平文HTTPでBearerキーをネットワークに流さないでください．公開読み取りを明示的に許可するには `GS_PUBLIC_READ=1`（登録・削除は常に認証必須）とします．

| 設定 | 既定 | 意味 |
|---|---|---|
| GS_API_KEY | 初回生成 | 管理・アクセス用Bearerキー（24文字以上） |
| GS_BIND | 127.0.0.1 | Dockerの公開インターフェース |
| GS_PORT | 8000 | Dockerの公開ポート |
| GS_SIGNING | 1 | 新規登録のJWS署名を有効化 |
| GS_PUBLIC_READ | 0 | 1なら認証なしで一覧・取得可 |

## 対応形式

- SPZ：拡張なしv4，SH0〜4，最大2,097,152レコード，256 MiB以下．Viewerの表示はSH0．RUB格納，既存ViewerのRDF出力．旧SPZと拡張付きSPZは拒否し，黙って属性を除去しません．
- GLB：自己完結型・非圧縮・float32・SH0の `KHR_gaussian_splatting` とノードTRS（LINEAR/STEP）の保守的サブセット．256 MiB以下，最大1,048,576 Gaussian，アニメーションを含め元のバイト列を維持します．一般GLB，外部バッファ，スキン，モーフ，圧縮GLB，高次SH GLBは未対応です．サーバの検証は全glTF仕様やViewer実行を保証するものではありません．
- PLY：標準的なbinary little-endian，float32，頂点のみの3DGS PLY．SPLAT：32バイト形式．公式SPZエンコーダーでv4へ変換します．RDF世界座標を仮定し，変換により量子化誤差が生じます．原本はサーバには保存しないので手元で保管してください．アップロード上限256 MiBです．
- カメラ：SceneのSPZ用INRIA `cameras.json` のみ．座標系は自動推定しません．モデルと同じ世界座標のカメラを登録してください．
- サムネイル：任意のPNG/JPEGを512px以内のPNGへ変換．Web ViewerからPNG撮影・登録・更新・削除が可能です．生成サービスのサムネイルは入力画像に由来します．

## Web Viewerと編集

「閲覧」でSPZ・GLBをブラウザで鑑賞できます．アニメーション再生，撮影カメラ選択，Scene/Object別操作，PNG撮影を備えます．描画にはブラウザ側のGPUを使用します．「編集」では名称・説明・タグ・種別・サムネイルを変更し，UUIDとモデル本体を維持して再署名します．同じ種別内で新しい重複名を拒否します．更新前にデータ領域全体と.envをバックアップし，旧版に戻す際はバックアップを復元してください．

## API

全操作の概要は [docs/API.md](docs/API.md) を参照してください．登録結果と詳細取得のレスポンスは `{ "manifest": {...}, "signature": "<compact JWS>" }` です．署名無効時は `null` です．コンテンツ本体は変更せず，独自ファイル形式を追加しません．

## 署名付き配信

初回起動時にP-256鍵ペアを生成し，秘密鍵をデータディレクトリに0600で保存します．署名はJWS ES256，SHA-256はモデル・カメラ・サムネイルのバイト列を対象にします．署名用公開鍵は `/v1/signing-key` で確認できますが，信頼の起点は管理者から別経路で取得した鍵または指紋です．HTTPS証明書の検証無効化はAPIキーや通信の保護を損ないます．署名でTLSを置き換えることはできません．

詳細は [docs/SECURITY.md](docs/SECURITY.md)．オフライン検証CLI `tools/verify-download.py` もあります．

## オプションの生成サービス（試験的機能）

**サーバ本体はGPU不要です．** モデルの登録・検索・署名・配信だけを行う場合，生成サービスの導入は必要ありません．

| 生成サービス | 用途 | 実行環境 |
|---|---|---|
| Idol | 単一画像 → Object / SPZ v4 | 独立GPUサービス |
| UniSHARP | 通常写真・360°ERP → Scene / SPZ v4 | 独立GPUサービス・非商用 |
| Mock | 既存SPZによる通信・登録試験 | CPU・開発専用 |
| GaussianArt v0.1.5 | 自由生成・魔法陣 → 静的SPZ / 動的GLB | 独立CPUサービス・魔法陣のLLMは任意 |

生成サービスは独立した実行環境を持ちます．Web管理画面の **Services** で接続先・専用APIキーをサービスごとに1回登録すると，利用可能な生成モデルを自動取得します．Generateでサービスと生成方式・出力形式を選択します．GaussianArtの4モデルを個別登録する必要はありません．モデルの追加・削除は接続テスト／更新で反映されます．ローカルの作品IDとリモートのジョブIDを分離し，旧画像生成APIも維持します．ジョブ管理・結果検証・署名・自動登録はServerが担当します．既存の個別登録は，ジョブとリモート削除完了後，同じURL・キーで1回登録すると統合できます．詳細：[dev2開発資料](docs/V040-DEV2.md)．

- [生成サービスの導入・試験手順（preview1）](docs/GENERATORS.md)
- [共通Generator API v1仕様](docs/GENERATOR-API.md)
- [Idol単体生成・モデル固定・属性変換](docs/IDOL.md)
- [UniSHARPのライセンス・座標系・変換仕様](docs/UNISHARP.md)

旧v0.2開発版のPullワーカーは更新前に停止してください．既存の登録済みモデル・署名秘密鍵・データベース・`.env`は維持します．旧方式の未完了ジョブは失敗として残り，再投入が必要です．既存の接続先は維持されます．

## IdolのDocker導入（GPUホスト）

NVIDIA Container ToolkitとDocker Composeを用意し，`nvidia-smi` でGPUを確認します．GPUホストの本リポジトリ内に，独立したキーを持つ `.env.idol` を作成してください（既存ファイルは上書きしません）．固定モデルのライセンスを確認した上で実行します．

```sh
umask 077
if [ ! -e .env.idol ]; then
  (set -C; printf 'GS_IDOL_KEY=%s\nGS_IDOL_BIND=127.0.0.1\nGS_IDOL_PORT=8101\n' "$(openssl rand -hex 32)" > .env.idol)
fi
docker compose --env-file .env.idol -f compose.idol.yaml build
docker compose --env-file .env.idol -f compose.idol.yaml run --rm idol download --accept-model-licenses
docker compose --env-file .env.idol -f compose.idol.yaml up -d
curl -fsS http://127.0.0.1:8101/health
```

別マシンから接続する場合は適切なバインドアドレス・ファイアウォール・HTTPSを構成し，Servicesに接続先と `GS_IDOL_KEY` を1回登録します．最初は32768 Gaussianで試験します．GPUイメージの既定はCUDA 12.8/x86_64向けで，ARM64やDGX Spark向けの検証済みレシピではありません．UniSHARPについても[導入手順](docs/GENERATORS.md)を参照してください．

## GaussianArt v0.1.5の導入

GaussianArtはIdol・UniSHARPと同じ生成サービス層に属する独立CPUエンジンです．LLM・日本語文字・魔法陣生成はGaussianArt側で行い，Serverはジョブと作品の管理・配信を担当します．ネイティブ起動とDocker運用の両方に対応する構成です．LLMのURL，モデル，APIキー，推論レベル等はGaussianArtの.envで管理し，Serverから変更しません．

生成ホストでGaussianArt自身のDockerfile・Composeを使用します．例えばdarkmoonで起動済みであれば，Server側のイメージ構築は不要です．新規導入時は次の手順を使います．

```sh
git clone --branch v0.1.5 https://github.com/takago/GaussianArt.git
cd GaussianArt
cp -n .env.example .env
chmod 600 .env
# 専用GS_GENERATOR_KEY，LLM接続設定，必要なバインドを.envに設定
docker compose up -d --build
curl -fsS http://127.0.0.1:8103/health
```

Servicesで到達可能な接続先（例：閉域開発環境の `http://darkmoon:8103`）を1回登録します．同一ホストのネイティブServerなら `http://127.0.0.1:8103` を使用できます．リモート通信は検証済みHTTPSを推奨し，閉域HTTPは明示許可と接続元制限を行います．上流ComposeはホストCAを読み取り専用マウントします．詳細：[GaussianArt導入](docs/GAUSSIANART.md)．任意のServer側ビルド補助も残しています．

### 生成済み7作品の登録

```sh
python tools/import-gaussianart-samples.py --samples /absolute/path/to/GaussianArt-v015/samples
python tools/import-gaussianart-samples.py --samples /absolute/path/to/GaussianArt-v015/samples --apply
```

1行目はローカル検証のみです．2行目は稼働中のServerに作品を登録します．`GS_API_KEY` は環境変数または非表示の入力で与えます．SHA-256と実際のGLB構造を検証し，同名・同一内容の作品は再登録しません．自動ダウンロードや上書きは行いません．ContentsのObjectsから閲覧できます．

## 開発・試験

`python -m pip install -r requirements-dev.txt` の後に `make test PYTHON=python` を実行します．公式SPZエンコーダーを導入していない場合は，対応する4件の試験がスキップされます．詳細は[開発・試験](docs/DEVELOPMENT.md)，[公開手順](docs/RELEASE-CHECK.md)を参照してください．

## 現状と今後

CPUサーバのLinux直接起動とQuestからの取得・表示は以前の正式版で確認済みです．今回，GaussianArtの別ホストDocker起動とdev2からの呼び出しを開発者が確認しました．開発環境ではv0.1.4（v0.1.5とservice.pyのGit blobが同一）のLLMなし魔法陣生成と7作品の登録・署名・配信，ブラウザフォーム試験を確認済みです．dev6ではHubのDocker運用とIdol・UniSHARPによる生成の動作報告を得ました．公式SPZの数値比較，実LLM自由生成，詳細なGPU性能評価，今回のQuest統合試験は別途必要です．UniSHARPの非商用条件を守ってください．まずソースのみのプレビュー版を公開し，追加検証後に正式版を検討します．詳細：[公開手順](docs/RELEASE-CHECK.md)．
