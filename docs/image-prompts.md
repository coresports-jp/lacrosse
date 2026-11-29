# 画像生成AIで写真ビジュアルを作るときのプロンプト

いまのキービジュアルと記事カバーは `scripts/make_visuals.py` で生成した抽象画（スティックとボール、フィールド）です。写真調の画像に差し替える方法は2つあります。どちらもビルドの変更は不要です。

## A. Gemini API で生成する（scripts/gen_images.py）

Google AI Studio の APIキーで、Gemini の画像モデル（既定 `gemini-nano-banana-2.1`）を呼びます。プロンプトは `docs/image-prompts.json`。**画像生成は有料**（無料枠なし。1枚あたり数円〜十数円。AI Studio で課金の設定が必要）。

1. APIキーを用意する: `~/.config/niche-sports/.env` に `GEMINI_API_KEY=...`（全スポーツ共通。どのリポジトリにも入れない）。環境変数 `GEMINI_API_KEY` でもよい
2. 試作: `python3 scripts/gen_images.py hero cover-recap`（`.cache/generated/` に保存。サイトは変わらない。`--all` で全部）
3. 確認して反映: `python3 scripts/gen_images.py --apply hero cover-recap`（`static/img/` に上書き）
4. 記事ごとのカバー: `python3 scripts/gen_images.py --article <slug>` → 確認 → `--apply --article <slug>`（`static/photos/` に保存し、前付けに `image`・`image_alt`・`image_credit: AI生成イメージ` を追加）
5. 元の抽象画に戻すときは `python3 scripts/make_visuals.py`

生成画像には見えない電子透かし（SynthID）が入ります。モデル名・料金は変わるので、使う前に AI Studio のドキュメントで確認してください。

## B. ほかの画像生成サービスで作る

Adobe Firefly、ChatGPT の画像生成、Midjourney などで作る場合は、下のプロンプトを使い、**同じファイル名・近いサイズ**で `static/img/` に上書きします。

## 守ること

- 実在の選手・チーム・大学・会場に見える画像を作らない（顔がはっきりわかる人物、ユニフォームの校名・チーム名・番号、ロゴ、スポンサー名、実在の競技場の看板）。
- 実際の試合の写真のように見せない。記事に使う場合は前付けに `image_credit: AI生成イメージ` を入れる（カバーの右下に表示される）。
- 画像内に文字を入れない（英字ラベルはサイト側で重ねる）。
- 生成サービスの利用規約で、商用利用・Web掲載が許可されている設定・プランで作る。

## 共通のトーン

> editorial sports photography, lacrosse, deep teal green and black color palette, single lime-yellow accent, soft film grain, shallow depth of field, cinematic side light, minimal composition with large empty area on the left for typography, no text, no logos, no numbers, faces not visible or heavily motion-blurred

（日本語で指示する場合）
> 雑誌のスポーツ写真。ラクロス。深いティールグリーンと黒を基調に、ライムイエローを1色だけ差し色に。フィルムの粒子感、浅い被写界深度、横からの光。左側に文字を載せる余白を大きく取る。文字・ロゴ・番号は入れない。顔は写さないか、動きでぶらす。

## ファイルごとのプロンプト

| ファイル | サイズ | プロンプト（共通のトーンに追加） |
|---|---|---|
| `static/img/hero.jpg` | 1800×1100 | close-up of a lacrosse stick head catching a ball mid-air, motion blur on the ball, player's gloved hands only, dusk stadium lights in the background bokeh |
| `static/img/cover-recap.jpg` | 1200×750 | after the whistle, lacrosse ball resting on dark artificial turf near the goal crease line, night game, dramatic top light |
| `static/img/cover-preview.jpg` | 1200×750 | empty lacrosse field before a match, goal net in the foreground, morning mist, teal-toned |
| `static/img/cover-standings.jpg` | 1200×750 | rows of stadium seats in a small sports ground, graphic shadows, calm, desaturated teal |
| `static/img/cover-memo.jpg` | 1200×750 | spectator's view from the stands of a lacrosse field, blurred players far away, a thermos and a match schedule on the bench |
| `static/img/cover-feature.jpg` | 1200×750 | macro of the woven mesh pocket of a lacrosse stick with a ball, orange rim light |
| `static/img/field-teal.jpg` | 1600×1000 | top-down view of a lacrosse field's artificial turf with white lines, very dark teal, subtle texture（ガイドの帯の背景。暗めに） |

## 記事ごとに画像を付ける場合

1. 上のトーンで作った画像を `static/photos/<記事のslug>.jpg`（横長 16:10 以上、幅1200px程度、300KB以下を目安）に置く。
2. 記事の前付けに追加する:

```
image: static/photos/2026-11-29-univ-first-round.jpg
image_alt: 夕方のフィールドに置かれたラクロスのボール（AI生成イメージ）
image_credit: AI生成イメージ
```

3. `python3 scripts/validate.py` で画像の有無を確認する。
