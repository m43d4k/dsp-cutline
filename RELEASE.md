# Cutline のリリース手順

[公開方針](SPEC.md#8-ビルドと公開方針)に従い、GitHub Release ではタグとリリースノートを公開する。
VST3 と CLAP はローカルでの検証に使い、ZIP やインストーラーを添付しない。

[ビルド環境](README.md#必要環境)に加えて mise、Git、Python 3.12（mise.toml で指定）を使う。
準備と公開には、GitHub.com のリポジトリを指す `origin` と認証済みの GitHub CLI（`gh`）が必要になる。
コマンドはリポジトリ直下で実行する。

## ローカルビルド

`mise run build` は [CMake プリセット](CMakePresets.json)の `cutline` で構成し、
Debug と共通の `build/` で `release` をビルドする。両形式の arm64、識別子、版番号を確認する。
生成したバンドルにローカル用のアドホック署名を付けて検証する。ホストへのインストールは行わない。

* `build/Cutline_artefacts/Release/VST3/Cutline.vst3`
* `build/Cutline_artefacts/Release/CLAP/Cutline.clap`

既存の依存を指定する場合は、先に [README の configure 手順](README.md#ビルド)で `build/` に設定する。
以前の Ninja 構成や別のソースパスを指す CMake キャッシュが残っている場合、タスクは上書きせず停止する。
旧ビルドとその中の依存を確認し、必要なファイルを保全してから再構成する。

## 版番号とノートの準備

1. `X.Y.Z` を対象の版番号に置き換えて `mise run prepare-release X.Y.Z` を実行する。
   `CMakeLists.txt` の版番号を更新し、公開済みの最大の `vX.Y.Z` タグ以降のコミットから
   `release-notes/vX.Y.Z.md` を作成する。初回は全履歴を使う。同じ版で再実行すると既存のノートを保持する。
2. 両形式のビルドと検証、CTest の3件、DSP ベンチマークの結果を確認する。
   ビルドに失敗した場合も準備済みの版番号とノートは残る。
3. ノートの先頭行を `# リリースタイトル`、以降を利用者向けの本文に仕上げる。
   `<!-- DRAFT -->` と作業用のコミット一覧を削除する。

## 公開前の確認と公開

1. [受け入れ条件](SPEC.md#7-受け入れ条件と検証範囲)に沿って Debug と Release、CI の pluginval、
   Ableton Live（VST3）と CLAP 対応ホストでの手動確認を済ませる。
   README、LICENSE、THIRD_PARTY_NOTICES、JUCE の利用資格も確認する。
2. 版番号とノートを含む変更をレビューし、公開対象のコミットを `origin` に push する。
   タスクはコミットや push を行わない。
3. `mise run release --dry-run` で公開先、タグ、HEAD、タイトル、本文を確認する。
   未コミットの変更、未完成のノート、対象コミットの GitHub 上での存在、既存タグと Release の衝突を検査し、
   再ビルドとテストを行う。タグや Release は作成しない。
4. 公開の承認後に `mise run release` を実行する。同じ検査を行い、GitHub 上の HEAD と同じコミットに
   軽量タグを作成して Release を公開する。途中で公開に失敗した場合、同じコミットを指すリモートの
   軽量タグは再利用できる。既存タグを上書きしない。

タスク自体のテストは `python3 -B -m unittest discover -s Tests -p test_release.py` で実行する。
GitHub へのアクセスとビルドコマンドはテスト内で置き換える。
