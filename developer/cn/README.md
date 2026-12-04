# NOVA 中文外挂（NOVA-CN）

给 [NOVA](../DEVELOPERS.md) 增加中文界面，**不修改上游任何源码**：中文的字符串、字形数据和渲染引擎全部放在这个目录里，
固件通过链接期的 `--wrap` 挂钩接入（见 `docs/PATCHES.md`）。

上游 `src/`、`gen/`、`build.sh` 一个字节都不动；升级上游时只需要重新跑一次 `build-cn.sh`。

## 目录

    cn/lang/zh.txt        中文翻译（上游 lang/<code>.txt 的格式，766 条）
    cn/fonts/             梦源黑体（Dream Han Sans CN）裁剪后的子集字体，OFL
    cn/tools/subset_font.py   字体裁剪：只保留 zh.txt 用到的字
    cn/tools/mkzh.py          生成 a:\NOVAZH.BIN（字符串 + 字形库 + 索引）
    cn/src/cn.c           运行时：翻译查表、字形按需读卡、字形缓存
    cn/build-host.sh      编译 PC 模拟器（带中文字体），用于截图和帧耗时基准
    cn/build-cn.sh        编译带中文外挂的固件（ARM）

## 为什么中文不能像其它语言那样放进 NOVALANG.BIN

上游的语言包整个读进 RAM（`src/i18n.c`，arena 到 `0x90a800`）。GX80 上可用的空闲 RAM 只有约 78 KB，
而中文字形在 24 px 下平均 170 B/字，六个字号加起来约 900 KB —— 放不下。

之前那版汉化卡顿，是因为在**绘制时按字读卡**：一帧要画上百个字，每个字一次 SD 读，一帧几百毫秒。

这里的做法：

1. 字符串表（约 30 KB）常驻 RAM，`tr()` 直接返回指针，零 IO。
2. 字形**按需**从卡上读，但一次读一整块（2 KiB，含十几个字），解出来的字形进 RAM 缓存；
   打开语言时把**最常用的前 N 个字**预读进缓存，滚动时基本不再读卡。
3. 字形查找是开放寻址哈希（O(1)），`tr()` 前面还有一层指针 memo，10 个分带的重复绘制不再重复算。

## 构建

    # 固件（release + test 两个 flavour，输出 developer/out/）
    cd developer && sh cn/build-cn.sh

    # PC 模拟器 + 帧耗时基准
    cd developer && sh cn/build-host.sh
    ./out/cn/sim out/cn "%60"        # 打印 ms/帧

## 许可

* 代码：与 NOVA 相同（MIT + Commons Clause）。
* 字体：梦源黑体 Dream Han Sans CN，SIL OFL 1.1（见 `fonts/LICENSE.txt`）。仓库里只放**裁剪后的子集**。
