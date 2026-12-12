# 展覧会ポスター帖

東京とその周辺の美術館・博物館・ギャラリーの展覧会を毎日自動で集めて、**ポスター一覧**と**カレンダー**で見られるようにするサイトです。GitHub Actions で収集し、GitHub Pages で配信します。

![ポスター一覧](docs/screenshot-grid.png)

- **ポスター**：開催中／まもなく終了／近日開幕、エリア、種別、キーワードで絞り込み。「あと3日」「NEW」などの目印つき
- **カレンダー**：月表示（開幕▶・最終日■、日付をクリックするとその日に見られる展覧会の一覧）と、会期を横棒で並べたタイムライン
- **会場**：巡回している会場ごとの取得状況（うまく取れていない会場がひと目でわかります）
- 「行きたい」リスト（ブラウザに保存）、最終日のリマインダーを .ics でカレンダーへ追加

※ スクリーンショットの画像はダミーです。画像のない展覧会は、タイトルを縦書きにした文字ポスターで表示します。

## しくみ

```
毎日 4:37（日本時間）GitHub Actions
  ├─ scraper.run    74の会場サイト＋アートコモンズを巡回 → data/exhibitions.json
  │                  ・robots.txt を守り、同じサイトへは2秒以上あけてアクセス
  │                  ・一覧ページから詳細ページを辿り、og:image・JSON-LD・本文の「会期」を読む
  │                  ・取得に失敗した会場は前回の結果を使う
  └─ scraper.build  SITE_PASSWORD があれば データ＋縮小画像を AES-256-GCM で暗号化 → dist/
                     → GitHub Pages へデプロイ（リポジトリには収集データも画像も入りません）
```

### マイナーな展覧会の拾い方

1. **各館の公式サイト**（`config/venues.yaml`）：大きな美術館に加えて、資生堂ギャラリー、ggg、G8、PGI、SCAI、BUG、ATELIER MUJI、戸栗美術館、刀剣博物館などの小規模な会場も巡回します。会場は YAML に数行足すだけで増やせます。
2. **国立新美術館「アートコモンズ」**：全国1,000以上の美術館・ギャラリーが展覧会を登録しているデータベース。東京都の新着から会期中のものを取り込みます（画像はなし・文字ポスターで表示）。貸し画廊の個展なども多く含まれます。
3. **手動追加**（`config/manual.yaml`）：どうしても自動で取れないものはここに書けば最優先で表示されます。

## 著作権への配慮と2つの公開モード

ポスターやキービジュアルには、デザインや作品の著作権があります。各館のサイトから画像をコピーして誰でも見られる場所に置くと、権利者の許可のない複製・公衆送信になるおそれがあります。そこで公開のしかたを2つに分けています。

| | 限定公開モード（`SITE_PASSWORD` あり） | 公開モード（`SITE_PASSWORD` なし） |
|---|---|---|
| 表示 | ポスター画像・紹介文・会期・リンク | 展覧会名・会場・会期・公式リンクのみ（文字ポスター） |
| 配信されるもの | 暗号化されたデータと画像（パスワードがないと中身は読めない） | 事実情報だけの JSON |
| 検索エンジン | `noindex` ＋ robots.txt で拒否 | `noindex` |
| 想定 | 自分や身近な人だけで使う | 誰に見られてもよい |

- 画像は長辺960px程度に縮小したものだけを使い、詳細画面には必ず公式ページへのリンクを置いています。
- 暗号化されたファイル自体は誰でもダウンロードできるので、**パスワードは推測されにくい長いもの**（12文字以上のランダムな文字列など）にしてください。パスワードを知っている人が増えるほど「限定」ではなくなる点にも注意してください。
- リポジトリには収集データ・画像を一切コミットしません（`.gitignore` で除外）。コードだけが公開されます。
- これは法的な助言ではありません。広く公開したい・人数の多いグループで共有したい場合は、画像を使わない公開モードにするか、各館に掲載の許可を得てください。

## セットアップ

1. このリポジトリを GitHub に置く（無料プランで Pages を使うには Public にします。コードだけが公開されます）
2. **Settings → Secrets and variables → Actions → New repository secret**
   - `SITE_PASSWORD`：閲覧用パスワード（設定しないと公開モードになります）
   - `ANTHROPIC_API_KEY`：任意。規則では会期が読めなかったページを Claude に読ませて補います
3. **Settings → Pages → Build and deployment → Source** を **GitHub Actions** にする
4. **Actions → 展覧会情報を更新 → Run workflow**（初回は20〜30分ほどかかります）
5. `https://<ユーザー名>.github.io/<リポジトリ名>/` を開く

その後は毎日自動で更新されます。

> 公開リポジトリで60日間コミットがないと、GitHub が定期実行を自動で止めます。止まったら Actions 画面から再開してください。

## 会場を増やす・直す

`config/venues.yaml` に追記します。

```yaml
- id: my-gallery            # 英数字の識別子
  name: ギャラリー〇〇
  area: 渋谷・表参道         # 絞り込みのエリア名
  kind: gallery             # museum / history / design / gallery
  list_url: https://example.jp/exhibitions/
  link_pattern: /exhibitions/\d+   # 任意：詳細ページのURLの形（自動判定がうまくいかないとき）
  render: true              # 任意：JavaScriptで描画されるサイト
```

サイトの「会場」タブで ⚠ や 0件 になっている会場は、`list_url` が古くなっているか、詳細ページのリンクを見分けられていません。手元で1会場だけ試せます。

```bash
pip install -r requirements.txt
python -m scraper.run --only my-gallery -v      # 取得結果を表示
SITE_PASSWORD=test python -m scraper.build       # dist/ を生成
python -m http.server -d dist 8000               # http://localhost:8000 で確認
python -m pytest -q                              # テスト
```

## ファイル構成

```
config/venues.yaml    巡回する会場（74件）とアートコモンズの設定
config/manual.yaml    手動で追加する展覧会
config/seed.yaml      初期データ（その会場の自動取得が0件のときだけ表示）
config/site.yaml      サイト名・暗号化の salt
scraper/              収集（run.py）・抽出（extract.py, dates.py, directory.py）・生成（build.py）
web/                  フロントエンド（ビルド不要の HTML / CSS / JS）
.github/workflows/    毎日の収集とデプロイ
```
