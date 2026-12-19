# Cutline

CutlineはApple Silicon Mac向けのステレオフィルタープラグイン（VST3／CLAP）である。
1〜8 poleのMinimum Phase Butterworthハイパス／ローパス、
-12〜+12 dBの出力ゲイン、ステレオユーティリティを提供する。

## 機能

* HP／LPごとのOn/Off、20 Hz〜20 kHz、1〜8 pole
* LR Swap、Filter Bypass、ステレオ入力のMono化
* 周波数と出力ゲインの平滑化
* Dry/WetとPole変更のクロスフェード
* float／double処理、0 samplesを含む可変ブロック、0 samplesレイテンシー
* APVTSによる全10パラメータのオートメーションと検証付き状態復元
* 20 Hz〜20 kHzの合成応答を表示する固定サイズのダークUI

スペクトラム、Linear Phase、オーバーサンプリング、モノ入出力バス／M/S、AU、Windowsには
対応しない。

## 必要環境

* Apple Silicon MacとXcode（Command Line Toolsを含む）
* CMake 3.22以上
* C++17対応コンパイラ
* Ninja（下記の例で使用）
* JUCE 8を利用するための適切なライセンス資格

依存するJUCEは8.0.14のcommit
`2cdfca8feb300fb424002ba2c2751569e5bacb64`へ固定している。既存のJUCE
checkoutを指定しない場合、CMakeがconfigure時に取得する。

## ビルド

[CMake プリセット](CMakePresets.json)で Ninja Multi-Config を使い、Debug と Release を
同じ `build/` に生成する。依存と CMake キャッシュを共有し、プラグインは
`build/Cutline_artefacts/Debug/` と `build/Cutline_artefacts/Release/` に分けて出力する。
旧 Ninja 構成からの移行時は、必要なファイルを保管してから空の `build/` で始める。

```sh
cmake --preset cutline
cmake --build --preset release --target Cutline_VST3 Cutline_CLAP
```

mise を使う場合は `mise run build` で同じ出力先に両形式をビルドし、
arm64、識別子、版番号、ローカル用のアドホック署名を検証できる。
版番号とノートの準備、配布用 ZIP の生成と公開は[リリース手順](RELEASE.md)を参照する。

既存のJUCE checkoutを使う場合は、最初のコマンドへ
`-DJUCE_DIR=/absolute/path/to/JUCE`を追加する。CLAP版をビルドする場合、CMakeが
[clap-juce-extensions](https://github.com/free-audio/clap-juce-extensions)と
そのサブモジュールを取得する。既存の再帰checkoutは
`-DFETCHCONTENT_SOURCE_DIR_CLAP_JUCE_EXTENSIONS=/absolute/path/to/clap-juce-extensions`
で指定できる。VST3だけをビルドする場合はconfigure時に
`-DCUTLINE_BUILD_CLAP=OFF`を指定し、ビルド対象から`Cutline_CLAP`を外す。

## インストール

[GitHub Releases](https://github.com/m43d4k/dsp-cutline/releases) の
`Cutline-vX.Y.Z-macOS-arm64.zip` を展開し、使用する形式をコピーする。

* `Cutline.vst3` → `~/Library/Audio/Plug-Ins/VST3/`
* `Cutline.clap` → `~/Library/Audio/Plug-Ins/CLAP/`

配布版はアドホック署名済みで、Apple の公証は受けていない。
ソースからビルドした場合は次のコマンドでコピーできる。

```sh
mkdir -p "$HOME/Library/Audio/Plug-Ins/VST3"
cp -R build/Cutline_artefacts/Release/VST3/Cutline.vst3 \
  "$HOME/Library/Audio/Plug-Ins/VST3/"

mkdir -p "$HOME/Library/Audio/Plug-Ins/CLAP"
cp -R build/Cutline_artefacts/Release/CLAP/Cutline.clap \
  "$HOME/Library/Audio/Plug-Ins/CLAP/"
```

Ableton LiveではVST3を、CLAP対応ホストではCLAPを再スキャンした後、ステレオトラックへ挿入する。

## テスト

上記の `cmake --preset cutline` で一度構成すれば、両構成のテストを実行できる。

```sh
cmake --build --preset debug
ctest --preset debug
cmake --build --preset release
ctest --preset release
```

DSPテストは全正式サンプルレート、1〜8 pole、HP／LPのカットオフ精度、傾斜、
極の安定性、float／double、境界入力を確認する。状態・Processorテストは不正状態
の拒否、状態往復、ステレオ限定、UI描画などを確認する。
Debug・Release ともに、各形式のバンドル完成後にアドホック署名を付け、ビルド時と CTest で署名を検証する。

Pole切替時のCPU負荷は次のコマンドで測定する。

```sh
cmake --build --preset release --target CutlineDspBenchmark
./build/Release/CutlineDspBenchmark
```

[リリース準備](RELEASE.md)では、ローカルで両形式のarm64とプラグイン識別子を確認し、テストとベンチマークを実行する。
リリース前にはVST3版をAbleton Liveで、CLAP版をCLAP対応ホストで手動確認する。
[仕様書](SPEC.md)に各検証の対象と受け入れ条件を記載する。

## ドキュメント

* [SPEC.md](SPEC.md): 目的、対象範囲、要件、受け入れ条件
* [DECISIONS.md](DECISIONS.md): 設計上の選択と採用理由

## ライセンス

Cutlineの自作コードには[MIT License](LICENSE)を適用する。JUCE、VST3 SDK、CLAP関連ライブラリには
個別のライセンスが適用される。詳細は
[THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES)を参照する。

## 制作者

[m43d4k](https://github.com/m43d4k)
