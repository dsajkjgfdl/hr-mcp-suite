# HR Source Data

这个目录只记录源数据放置约定，不提交真实 HR 数据。

服务器部署时，把文件放到：

```text
/data/hr/source/基本信息_filled_new.xlsx
/data/hr/source/import_compressed.py
```

然后在 `/opt/deer-flow/deployment/hr-boss/.env` 中确认：

```dotenv
HR_KG_SOURCE_DIR=/data/hr/source
HR_EXCEL_FILE=基本信息_filled_new.xlsx
HR_IMPORT_SCRIPT_FILE=import_compressed.py
```

Excel 更新后，需要重新执行 DeerFlow 的 `hr-data-builder` 数据重建流程。
