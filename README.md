# TagPreview 一键导入器

把一个文件夹里的图片按"画师=文件夹/前缀"批量导入到 [TagPreviewManager](https://github.com/) 的库里，自动创建/合并 tag、归类、生成缩略图。

适合一次性把已有的画师参考图整理进 TagPreviewManager，省得手动一个个加。

## 安装

需要 Python 3.10+，标准库 + tkinter（Windows 自带），无第三方依赖。

## 启动

```bash
python tagpreview_importer_gui.py
```

或双击 `run.bat`。

## 用法

1. **TagPreview 根目录**：选 `TagPreviewManager.exe` 所在文件夹（即包含 `data/library.json` 的那层）。导入器会自动找当前目录或上级目录里的 `tagpreview` 文件夹。
2. **要导入的文件夹**：选你存画师参考图的文件夹。
3. **数据集**：选目标数据集（默认 `整理01`）；数据集不存在会自动建。
4. **一级分类**：要把这批 tag 归到哪个分类（默认"画师"）。
5. **执行**。完成后能看到导入了多少个 tag、多少张图、跳过多少。

### 命名约定

- **子文件夹模式**：`要导入的文件夹/<画师名>/*.png`，每个子文件夹名就是 tag 名。
- **前缀模式**：单层目录里 `<画师名>__xxx.png`，双下划线前的部分作为 tag 名。

跳过列表（`SKIP_NAMES`）里的通用词（如 `chair`、`indoors`、`pixel art`）会自动忽略，不会建成新 tag。

## 打包成 exe

```bash
pyinstaller tagpreview_importer.spec
```

产物在 `dist/TagPreview一键导入器/`。

## 下载

预编译的 Windows 版在 [Releases](../../releases) 里下载。
