@echo off
chcp 65001 > nul
:: 打包脚本（与 image-viewer.spec 等价）
:: excludes 里排除的是本程序用不到的重型库：不加的话 exe 会从约 30MB 涨到约 95MB
pyinstaller --onefile --windowed --noconsole ^
--name "图片查看器" ^
--exclude-module matplotlib ^
--exclude-module scipy ^
--exclude-module pandas ^
--exclude-module PyQt5 ^
--exclude-module PyQt6 ^
--exclude-module PySide2 ^
--exclude-module PySide6 ^
--exclude-module IPython ^
--exclude-module notebook ^
--exclude-module jupyter ^
--exclude-module pytest ^
--exclude-module sphinx ^
--exclude-module sqlite3 ^
reminder_app.py

echo.
echo 构建完成！可执行文件位于 dist 目录下
echo 文件名称：图片查看器.exe
echo.
pause
