# GaussianSplat-Server v0.3.0-preview1

SPZ・Gaussian GLBの登録，蓄積，検索，署名付き配信を行うCPUベースのサーバです．GaussianSplat-DotNet v0.1.9をモデル形式の互換性基準とし，v0.2.2のViewerと連携します．

> ソース公開のプレビュー版です．本体はGPU不要です．生成サービスのGPU実推論およびDocker実行は未検証です．v0.1.0は安定版として維持します．

## Docker Compose（未検証の導入手順）

LinuxでDocker EngineとComposeプラグインを用意してください．

```bash
bash tools/init-env.sh
docker compose up -d --build
docker compose logs -f server
```

ブラウザで `http://localhost:8000/` を開き，`.env` 内の `GS_API_KEY` を入力して接続します．モデルファイルを選び，SceneまたはObjectとして登録します．登録済みモデルの検索，ダウンロード，削除，任意のサムネイルとINRIAカメラJSONの保存ができます．`/docs` はSwagger UIです．

初回ビルドにはパッケージ取得と公式SPZソースのコンパイルが必要です．Dockerのビルドは作成環境では未実行です．GPU不要です．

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

既定はlocalhost限定・全API認証必須・配信署名ONです．別端末への公開は `.env` の `GS_BIND` をLAN側のIPに変更し，ファイアウォールとTLSリバースプロキシを設定してください．本構成はTLS終端を含みません．平文HTTPでBearerキーをネットワークに流さないでください．公開読み取りを明示的に許可するには `GS_PUBLIC_READ=1`（登録・削除は常に認証必須）とします．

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
| GaussianArt v0.1.0 | テキスト → 静的SPZ / 動的GLB | 独立CPUサービス・外部LLM |

生成サービスはそれぞれ独立したDockerfileとCompose設定を使用し，同一ホストまたは別ホストで起動できます．Web管理画面の **Services** で接続先・モデル・生成サービス専用APIキーを登録し，Generateで選択します．ジョブ管理と生成結果の検証・署名・自動登録はCPUサーバが担当します．生成サービスがない場合でもContentsはそのまま利用できます．リモートプロセスの起動・停止は管理者が行い，Worker Managerは設けません．

- [生成サービスの導入・試験手順（preview1）](docs/GENERATORS.md)
- [共通Generator API v1仕様](docs/GENERATOR-API.md)
- [Idol単体生成・モデル固定・属性変換](docs/IDOL.md)
- [UniSHARPのライセンス・座標系・変換仕様](docs/UNISHARP.md)

旧dev2/dev3ワーカーは更新前に停止してください．既存の登録済みモデル・署名秘密鍵・データベース・`.env`は維持します．旧方式の未完了ジョブは失敗として残り，再投入が必要です．生成サービスの接続先は新規登録してください．

## 開発・試験

`python -m pip install -r requirements-dev.txt` の後に `make test PYTHON=python` を実行します．公式SPZエンコーダーを導入していない場合は，対応する4件の試験がスキップされます．詳細は[開発・試験](docs/DEVELOPMENT.md)，[公開手順](docs/RELEASE-CHECK.md)を参照してください．

## 現状と今後

CPUサーバのLinux直接起動とQuestからの取得・表示は以前の正式版で確認済みです．今回のプレビュー版はCPU上の模擬生成サービスによるHTTP統合試験に加え，Web Viewer・コンテンツ編集・GaussianArt連携を対象とします．GPU実推論・公式SPZ実変換・Dockerビルド／起動・今回のQuest実機試験は未確認です．UniSHARPのコード・モデルの非商用条件を守ってください．今回はソースのみのプレビュー版です．GPU実機検証後に正式版を検討します．GaussianArt v0.1.0との連携を追加し，dev4-fix1の動作をユーザ環境で確認しました．静的SPZ生成・Docker・Quest連携の追加検証，UI改善，多視点再構築は今後の課題です．詳細：[GaussianArt連携](docs/GAUSSIANART-DEV4.md)．
