# 運用管理 / Maintenance (v0.7.1)

本版は既存の管理対象 Docker 構成に対する運用管理機能を提供します．v0.5.1-dev1でHub単独更新・ロールバックを実機確認済みですが，生成サービス更新と障害時復旧は実機未検証です．REST API，カタログ，生成エンジンのプロトコル，モデル形式，既存 Compose プロジェクト・ボリューム・設定ファイルは変更しません．各環境で隔離試験を行ってから適用してください．

## まず確認する / Inspect first

管理用の Git チェックアウト（導入時の `.env*` と `.hub/` があるディレクトリ）で実行します．以下は停止やビルドを行いません．

```sh
bash manage.sh status
bash manage.sh version
bash manage.sh check-update
bash manage.sh check-update --include-preview
bash manage.sh update server --target v0.7.1
```

- `version` は管理ソースのバージョンと Git HEAD，Docker コンテナの実際のイメージ ID，判明したバージョンを区別します．旧イメージで確認できない情報は `unknown` と表示します．GaussianArt の上流タグは Hub と別です．
- `check-update` は公開 GitHub Releases の最新100件までを確認し，数値でバージョンを比較します．正式版を既定とし，`--include-preview` でプレビュー・RCを含めます．draft・devタグは除外します．管理ソースとの比較結果と公開最新版を表示します．稼働版とは `version` の出力を比較してください．ネットワーク障害時に最新版と推測しません．
- `update` は既定では計画表示のみです．`--target` 省略時は管理ソースより新しい公開版を候補にします．実際の更新は明示タグ・`--apply --ack-stop` が必須です．計画表示だけでは候補の取得・構成の検証をしません．

## Update one managed service / 個別更新

**必ず最初に隔離試験を行い，適用前に全クライアントの新規生成・作品編集・登録・削除を止めてください．直接生成エンジンを使うクライアントも停止します．** `--ack-stop` は管理者がこの状態を維持することを確認するフラグで，REST API を強制的に遮断する機能ではありません．ジョブが queued/running またはリモート後処理待ちの状態では拒否します．安全のため，本版は管理対象のローカル Hub が稼働する環境のみを自動更新の対象とします．別ホストの単独生成サービスは従来の手動運用で管理します．

```sh
# 公開済みタグがあるときのみ（公開後）
bash manage.sh update server --target v0.7.1
# 確認・バックアップ・個別更新の適用
bash manage.sh update server --target v0.7.1 --apply --ack-stop
```

管理ソースが旧版の場合は，新しい管理ソースに切り替えてから更新します．未コミット変更や中断中のGit操作がないことを確認して，既存の導入ディレクトリで `git fetch origin tag v0.7.1` と `git switch --detach v0.7.1` を実行してください．旧開発ブランチは維持されます．設定やボリュームは削除しません．

開発版を試す場合は，内容をレビュー・コミットした上で明示的にローカルタグを作成します．この方法は公開リリースの検証を省略するため，本番無人更新には利用しないでください．

```sh
git tag v0.6.0-dev3  # レビュー・試験済みの HEAD のみ
bash manage.sh update server --target v0.6.0-dev3 --local-tag
bash manage.sh update server --target v0.6.0-dev3 --local-tag --apply --ack-stop
```

### 開発版のパッチ適用 / Safe development patch application

管理ソースと稼働イメージは別の版になり得ます．開発パッチの基準は稼働版ではなく，Git上の指定されたコミットです．`git status` と `git log -1 --oneline` を確認し，`git am` が中断している場合は内容を確認して `git am --abort` で取り消します．公開版から分岐する場合は `git fetch origin tag v0.6.1` と `git switch -c dev/NEW v0.6.1` を使用し，古い開発ブランチを無理にfast-forwardしません．追加パッチは指定された直前の開発版から適用します．`git am --no-3way PATCH && python3 tools/check-release.py tree && python3 tools/check-release.py version && git tag NEW` のように連結し，失敗したら後続処理を実行しないでください．既存ブランチ・タグは勝手に上書きせず，状態を確認してください．この操作では稼働イメージは更新されません．

Idol・UniSHARP を更新する場合だけ `server` を対象のサービス名に置き換えます．既存 GPU 依存関係やキャッシュは維持しますが，新しいビルドにはディスク容量とネットワーク接続が必要です．候補イメージで小規模な CUDA/BF16 試験を行いますが，GPU推論の受入試験は自動では行いません．GaussianArt は独立リポジトリの固定リビジョンを使用します．v0.7.1では管理対象Artの固定上流タグを取得・コミット照合し，候補を個別ビルドします．同じ版の明示更新でも再ビルドします．管理ソースを対象のHub版に切り替えてから `bash manage.sh update gaussianart --target v0.7.1 --apply --ack-stop` を実行してください．オフラインで候補のバージョンとTLS設定を検証し，稼働イメージと設定を保持してから再作成します．ArtのLLM疎通は更新後に `sync-ai` と `test-llm` で確認します．設定同期後の自動ロールバックは設定変更検査により拒否されるため，必要なら設定を個別にレビュー・復旧してください．

### 更新処理と制限

1. Git の作業ツリー，タグ，管理対象コンテナの所有権，Compose の設定ハッシュ，ジョブ状態を検証します．ローカルタグ以外は公開リリースと `origin` のタグを照合します．`git pull` や `git reset` は使用しません．
2. タグが指すコミットから `git archive` で一時ディレクトリにソースを展開し，別の候補イメージタグにビルドします．秘密情報やモデルキャッシュはビルドコンテキストに入れません．候補側の対象 Compose 定義が現在と異なるときは自動更新を拒否します．構成変更を伴う更新は別途移行計画が必要です．
3. 稼働中の旧イメージに保持用タグを付け，設定と実際のコンテナの同一性を再確認します．Hub のみ停止してカタログ全体と設定をバックアップします．生成サービスの場合は設定だけをバックアップし，Hub を停止しません．
4. `.hub/update-SERVICE.json` に復旧情報を記録し，`.hub/image-SERVICE.json` に対象イメージを固定します．対象サービスだけ `up --no-deps --no-build --pull never` で再作成します．元のマウント・公開ポート・ネットワークが一致すること，認証付き API が起動することを確認します．HubではWebUI・Viewerの静的ファイル・OpenAPI・有効時のMCP初期化も確認します．Hub はカタログ DBの論理フィンガープリントも比較します．
5. 失敗時は旧イメージへの復帰を試みます．Hub のデータがバックアップと厳密に一致しない場合は自動復旧を拒否し，停止状態とバックアップを維持します．成功後も旧イメージは削除しません．

`update` は管理用 Git HEAD や他のサービスの Compose 定義を変更しません．`image-SERVICE.json` があるサービスの再作成では固定済みイメージを使用し，イメージがない場合は pull しません．手動の `docker compose` はこの追加ファイルを自動で読まないため，管理対象環境では `manage.sh` を利用してください．コンテナをアンインストールしても，保持用イメージと復旧情報は残ります．再導入前には内容をレビューしてください．

操作の排他は Unix ユーザ単位のローカルロックです（別チェックアウトも対象）．別アカウントや直接 Docker を操作する管理者には効きません．同時に操作しないでください．GPU/CPU/ストレージの資源競合，外部操作やネットワーク障害まで完全に防げるわけではありません．

## Embedded MCP / 内蔵 MCP

`bash manage.sh config-mcp server --mcp-mode read|generate|off --ack-stop` で内蔵MCPを設定します．詳細と旧コンテナからの移行は [MCP](MCP.md) を参照してください．設定変更はHubだけを再作成し，独立した `.hub/mcp-server.json` をバックアップします．以前のイメージへの復帰は設定の一致が必要です．

## Rollback / 復旧

```sh
bash manage.sh rollback server
# 管理者がクライアントを停止し，直近の更新記録とバックアップを確認した後
bash manage.sh rollback server --apply --ack-stop
```

直近の更新記録のみが対象です．実際のコンテナ，イメージ ID，プロジェクト，設定が記録と異なる場合は拒否します．Hub のデータアーカイブ内の非DBファイルや，既知の追加スキーマだけを正規化したDBの論理内容が旧バックアップと一致しない場合も拒否します．これは誤って新しい作品やデータベースを失うことを避けるための保守的な条件です．データは上書きしません．

`recovery-required` の場合は `.hub/update-SERVICE.json`，`manage.sh status`，`manage.sh logs SERVICE`，バックアップを確認します．むやみに `setup.sh` や `restart` を繰り返さないでください．復旧できない場合は対象を停止したまま，隔離環境でバックアップを検証し，互換性を確認してから手動復旧します．[バックアップと復元](BACKUP-RESTORE.md)を参照してください．

## Acceptance / 実機合格条件

1. 更新前の実コンテナ ID・イメージ ID・ポート・プロジェクト名・マウントを控える（秘密情報を外部へ送らない）．
2. バックアップの検証と新規ボリュームへの復元試験を行う．
3. Hub だけを更新し，それ以外のコンテナ ID が維持されていることを確認．WebUI，認証，既存作品の閲覧・署名付き配信，登録済み生成サービスを確認．
4. 個別生成エンジンは必要な場合だけ更新し，他のコンテナ ID が変わらないことを確認．SPZ/GLB の生成と登録を実機確認する．
5. 隔離環境でビルド失敗・起動失敗・管理コマンド中断・復旧のテストを行う．本番環境で故意の障害注入はしない．

以前のイメージにWebUI権限不具合が残っている場合，旧イメージの復帰自体は成功しても新しい正常性確認に失敗することがあります．`recovery-required` のまま保留し，実行中のイメージとログを確認してください．応急処置はコンテナ再作成で失われます．本版はアプリケーションのソース・静的ファイルの権限のみ正規化し，永続ボリュームや秘密情報の権限は変更しません．

## AI schema migration (v0.7.0)

Use the new manager source for the update. Additive AI tables and nullable job fields are normalized on a read-only snapshot when comparing catalogue fingerprints. Automatic rollback compares all non-DB files and the complete logical database after the known migration, and refuses if data or AI settings have changed. See [AI services](AI-SERVICES.md#update-and-rollback).

## v0.7.5 MCP / APIキー共通化

v0.7.4からは既存の実効Compose設定を維持してv0.7.5の管理ソースに切り替え，Hub本体のみを更新します．新イメージ起動時点でMCPも `GS_API_KEY` を使用し，旧専用キーを拒否します．クライアントの認証情報を変更してください．更新後に既存モード（readまたはgenerate）で `bash manage.sh config-mcp server --mcp-mode generate --ack-stop`（generateの場合）を実行すると現用オーバーレイから旧キーが削除されます．`--mcp-hosts` を省略すると既存Hostリストを維持します．MCPが無効なら設定不要です．設定変更後は以前のイメージへの自動ロールバックが設定差異で拒否される場合があるため，バックアップを保管し復旧時は設定もレビューしてください．共通キーはRESTの管理権限を持ちます．

## v0.7.4 MCP / リモートHTTPS

v0.7.3からは既存の実効Compose設定を変更せず，v0.7.4の管理ソースに切り替えてHub本体だけ更新します．次に，必要に応じて `bash manage.sh config-mcp server --mcp-mode read --mcp-hosts michael.example.edu:37750 --ack-stop` を実行します（既存の生成許可を維持する場合は generate）．既存のMCPキーとデータを維持します．詳細は[MCP](MCP.md)．

## v0.7.3 TLS / 鍵管理

既存v0.7.2の署名設定と実効Compose設定を維持したまま更新し，その後で必要に応じてCAオーバーレイを適用し，Caddy等で外部TLS終端を設定してください．管理スクリプトは新設されたTLS設定を含むSQLite移行を正規化します．詳細は[TLS移行手順](TLS.md)を参照してください．外部PKIのファイル自体はHubのバックアップ対象ではありません．

## v0.7.9 catalogue migration

Use v0.7.8 to back up and clear legacy signatures and remove the obsolete signing key before updating. Stop writes and finish all jobs. Use the v0.7.9 manager to compare the normalized catalogue before and after the update. The empty legacy column is dropped on startup; a nonempty column is rejected. Image-only rollback across this one-way migration is intentionally refused by the strict backup comparison. Restore the verified pre-update backup to an isolated volume and validate it before any manual recovery; never overwrite a live volume. Existing backups retain all archived files.

## v0.7.10 maintenance fix

The v0.7.9 manager starts an unnecessary transaction before the catalogue snapshot, causing update/rollback probes to fail. Use the v0.7.10 manager; no database or Compose changes are needed when upgrading from v0.7.9. Keep submissions paused and finish jobs as usual.
