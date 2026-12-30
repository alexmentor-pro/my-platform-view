# Схемы блоков

`blocks.schema.json` — JSON Schema содержимого (`content`) и ключа (`answer_key`) каждого типа блока. Источник истины — `apps/api/app/content/blocks.py`; файл выгружается оттуда:

```powershell
cd apps/api; .venv\Scripts\python -c "import json; from app.content.blocks import json_schemas; open('../../packages/block-schemas/blocks.schema.json','w',encoding='utf-8').write(json.dumps(json_schemas(),ensure_ascii=False,indent=1))"
```

Нужен импорту docx (этап 4): разметка через Claude возвращает блоки строго по этой схеме.
