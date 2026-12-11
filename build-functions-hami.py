# Build the `functions` array for agent حامی: csis-graph tools as rest functions
# pointing at the REST→MCP bridge (mcp-rest-bridge.py on host port 8892).
import json

BRIDGE = "http://host.docker.internal:8892/call/{name}"

def prop(**kw):
    return kw

TOOLS = [
    {
        "name": "graph_ask",
        "description": "پاسخ پرسش‌های آزاد درباره‌ی مرکز خدمات حوزه‌های علمیه (csis.ir): سؤال را متنی بده؛ جست‌وجو می‌کند و بافت گراف مرتبط را برمی‌گرداند. برای هر سؤال اطلاعاتی بهتر از این ابزار شروع کن.",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": prop(type="string", description="پرسش کاربر به فارسی."),
                "limit_per_term": prop(type="integer", description="حداکثر نتیجه در هر واژه (پیش‌فرض ۵)."),
            },
            "required": ["question"],
        },
    },
    {
        "name": "graph_search",
        "description": "جست‌وجو روی نام موجودیت‌های گراف csis.ir (خدمات، استان‌ها، اطلاعیه‌ها، سازمان‌ها، ...).",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": prop(type="string", description="عبارت جست‌وجو."),
                "label": prop(type="string", description="اختیاری: نوع موجودیت مثل Service، Province، Announcement، Organization."),
                "limit": prop(type="integer", description="حداکثر نتایج (پیش‌فرض ۲۵)."),
            },
            "required": ["query"],
        },
    },
    {
        "name": "graph_node",
        "description": "دریافت یک موجودیت گراف با کلید اصلی آن (شناسه‌ی سرویس، slug استان، URL، ...).",
        "input_schema": {
            "type": "object",
            "properties": {
                "key": prop(type="string", description="کلید اصلی موجودیت."),
            },
            "required": ["key"],
        },
    },
    {
        "name": "graph_neighbors",
        "description": "همه‌ی ارتباط‌های یک موجودیت در گراف.",
        "input_schema": {
            "type": "object",
            "properties": {
                "key": prop(type="string", description="کلید اصلی موجودیت."),
                "rel_type": prop(type="string", description="اختیاری: محدود به یک نوع رابطه."),
                "direction": prop(type="string", description="one of: out، in، both (پیش‌فرض both)."),
                "limit": prop(type="integer", description="حداکثر همسایه‌ها (پیش‌فرض ۵۰)."),
            },
            "required": ["key"],
        },
    },
    {
        "name": "graph_path",
        "description": "یافتن مسیر ارتباط بین دو موجودیت در گراف (حداکثر ۶ پرش).",
        "input_schema": {
            "type": "object",
            "properties": {
                "a": prop(type="string", description="موجودیت اول."),
                "b": prop(type="string", description="موجودیت دوم."),
                "max_hops": prop(type="integer", description="حداکثر تعداد پرش (پیش‌فرض ۶)."),
            },
            "required": ["a", "b"],
        },
    },
    {
        "name": "graph_ontology",
        "description": "فهرست کاملschemaی گراف: برچسب‌های گره، کلید و ویژگی‌ها، و انواع رابطه. قبل از نوشتن کوئری یا حدس‌زدن نام برچسب این را صدا بزن.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "graph_stats",
        "description": "آمار گراف: تعداد گره‌ها به تفکیک نوع و تعداد روابط.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]

functions = []
for t in TOOLS:
    functions.append({
        "name": t["name"],
        "description": t["description"],
        "implementation": "rest",
        "method": "post",
        "url": BRIDGE.format(name=t["name"]),
        "input_schema": t["input_schema"],
    })

with open("functions-hami.json", "w", encoding="utf-8") as f:
    json.dump(functions, f, ensure_ascii=False, indent=2)
print(f"wrote functions-hami.json with {len(functions)} functions")
