# バックアップと復元 / Backup and recovery

v0.5.1-preview1 は管理対象 Hub のカタログを停止して整合したバックアップを作ります．本番ボリュームへの自動上書き復元は意図的に提供しません．

## 作成と確認

全クライアントの書き込み・生成を停止し，ジョブ終了・リモート後処理完了を確認してください．Hub が稼働中ならジョブ状態も検査し，バックアップの後に元のコンテナを再起動します．停止中の Hub は起動しません．

```sh
bash manage.sh backup server --ack-stop
# 直前の出力に表示された正確なディレクトリを指定
bash manage.sh verify-backup --backup-dir .hub/backups/ACTUAL_DIRECTORY
```

`.hub/backups/` の各バックアップには次が含まれます．

- `data.tar.gz`：カタログ DB，作品，ジョブ入力，署名秘密鍵を含む `/data` 全体．生成サービスのみの更新時は存在しません．
- `config.tar.gz`：管理対象 `.env`，`.env.idol`，`.env.unisharp`，`.env.gaussianart`，`.hub/server-project`，ポート・バインド・内部ネットワーク・イメージ固定の設定，管理対象 GaussianArt の LLM 設定（存在するファイルのみ）．外部に置いた任意の設定ファイル，CA，チェックポイント，モデルキャッシュ，ソースの全履歴，Docker イメージ本体は含みません．必要に応じて別途保護してください．
- `metadata.json`：作成日時，プロジェクト・ボリューム，対象サービス，旧イメージ ID，管理ソースのバージョン・Git コミット，作品件数．
- `SHA256SUMS`：上記アーカイブとメタデータのハッシュ．`COMPLETE` は検証成功後にのみ作成します．

バックアップは0600/0700の私有ファイルです．オフホストへコピーする場合はアクセス制御・暗号化を行い，Gitや公開ストレージへ置かないでください．SHA-256 は破損検出であって悪意ある書き換えへの電子署名ではありません．

`verify-backup` はアーカイブの安全なファイル種別・パス，チェックサム，SQLite `quick_check`，登録済み各作品のマニフェストに記録されたサイズ・SHA-256，署名付き作品がある場合の鍵の存在を確認します．署名鍵の暗号学的検証・実際の Viewer 表示は別の受入試験です．旧 v0.5.0-preview1 のバックアップ形式はこのコマンドの対象外です．旧方式での `sha256sum -c SHA256SUMS` と手動復元を利用してください．

## 隔離復元試験（Docker 実機上で管理者が行う）

以下はカタログデータ付きの検証済みバックアップ専用です．既存の本番ボリューム名を使わないでください．空き容量を確認します．`IMAGE` は metadata.json に記録された完全な `sha256:...` イメージ ID とします．旧イメージがなければ，別途保存したイメージから復元してください．`docker save` / `docker load` は必要なイメージだけを対象とします（上流モデルの配布条件に注意）．

```sh
# bash; 自分のバックアップディレクトリに置き換える
BACKUP=.hub/backups/ACTUAL_DIRECTORY
bash manage.sh verify-backup --backup-dir "$BACKUP" || exit 1
IMAGE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image"])' "$BACKUP/metadata.json")
[[ "$IMAGE" =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
docker image inspect "$IMAGE" >/dev/null || exit 1
VOL="gs-hub-restore-test-$(date +%s)-$$"
if docker volume inspect "$VOL" >/dev/null 2>&1; then exit 1; fi
docker volume create --label org.gaussiansplat.hub=restore-test "$VOL" || exit 1
# 既存のボリュームを使わず，隔離した空のボリュームだけへ復元
docker run --rm -i --pull never --network none --user 0:0 \
  --mount "type=volume,src=$VOL,dst=/data" --entrypoint tar "$IMAGE" \
  -C /data -xzpf - < "$BACKUP/data.tar.gz" || exit 1
# Docker イメージ内の実行ユーザで DB が読めることを確認
docker run --rm --pull never --network none \
  --mount "type=volume,src=$VOL,dst=/data" --entrypoint python "$IMAGE" \
  -c 'import sqlite3; c=sqlite3.connect("/data/catalog.sqlite3"); assert c.execute("PRAGMA quick_check").fetchall()==[("ok",)]; print("contents:",c.execute("SELECT count(*) FROM contents").fetchone()[0])'
printf 'Isolated restored volume: %s\n' "$VOL"
```

さらに隔離コンテナでカタログを起動し，元の署名公開鍵と作品の署名・配信ファイルを照合してください．ネットワークを隔離し，ホストポートを公開せず，実運用 API キーや LLM への接続を使わないようにします．この手順は Docker 実機での検証が必要であり，プレビュー版の CPU 回帰試験だけで成功を保証しません．

確認後に試験ボリュームを削除する場合は，`docker volume inspect "$VOL"` で `org.gaussiansplat.hub=restore-test` と完全な名前を確認し，そのボリュームだけ削除します．本番カタログに復元する際は現在のデータも別途バックアップし，停止・互換性確認・利用者の承認を行う別作業とします．
