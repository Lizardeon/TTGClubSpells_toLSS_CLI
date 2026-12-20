import argparse
import html as html_lib
import json
import re
import requests
from pathlib import Path
from typing import Any

BASE_URL = "https://new.ttg.club/api/v2/spells"

# { @tag  содержимое_до_|  [ | хвост ] }
TAG_RE = re.compile(r"\{@(?P<tag>\w+)\s+(?P<body>[^{}]*?)\}")

# --- Словари ---

SCHOOL_MAPPING = {
    "Ограждение": "abj",
    "Вызов": "con",
    "Прорицание": "div",
    "Очарование": "enc",
    "Воплощение": "evo",
    "Иллюзия": "ill",
    "Некромантия": "nec",
    "Преобразование": "trs",
}

CLASS_MAPPING = {
    "Изобретатель": "artificer",
    "Бард": "bard",
    "Жрец": "cleric",
    "Друид": "druid",
    "Паладин": "paladin",
    "Следопыт": "ranger",
    "Чародей": "sorcerer",
    "Колдун": "warlock",
    "Волшебник": "wizard",
}

STANDARD_CLASS_IDS = set(CLASS_MAPPING.values())

DAMAGE_TYPES_MAPPING = {
    # Формы, которые встречаются в тексте
    "излучением": "radiant", "излучению": "radiant",
    "огнём": "fire", "огнем": "fire", "огню": "fire",
    "холодом": "cold", "холоду": "cold",
    "молнией": "lightning", "молнии": "lightning",
    "электричеством": "lightning", "электричеству": "lightning",
    "звуком": "thunder", "звуку": "thunder",
    "кислотой": "acid", "кислоте": "acid",
    "ядом": "poison", "яду": "poison",
    "психической энергией": "psychic", "психической энергии": "psychic",
    "некротической энергией": "necrotic", "некротической энергии": "necrotic",
    "силовым полем": "force", "силовой энергией": "force", "силовой энергии": "force",
    "дробящего": "bludgeoning", "дробящий": "bludgeoning", "дробящим": "bludgeoning",
    "дробящую": "bludgeoning", "дробящей": "bludgeoning",
    "колющего": "piercing", "колющий": "piercing", "колющим": "piercing",
    "колющую": "piercing", "колющей": "piercing",
    "рубящего": "slashing", "рубящий": "slashing", "рубящим": "slashing",
    "рубящую": "slashing", "рубящей": "slashing",
    "психического": "psychic", "психический": "psychic", "психическая": "psychic",
    "некротического": "necrotic", "некротический": "necrotic", "некротическая": "necrotic",
    "огненного": "fire", "огненный": "fire", "огненная": "fire",
    "холодного": "cold", "холодный": "cold", "холодная": "cold",
    "звукового": "thunder", "звуковой": "thunder",
    "кислотного": "acid", "кислотный": "acid",
    "ядовитого": "poison", "ядовитый": "poison",
    "силового": "force", "силовой": "force",
    "электрического": "lightning", "электрический": "lightning",
    "священного": "radiant", "святого": "radiant",
    "излучения": "radiant", "излучение": "radiant",
    
    
    
    
}


SAVE_ABILITIES_MAPPING = {
    "силы": "str",
    "ловкости": "dex",
    "телосложения": "con",
    "интеллекта": "int",
    "мудрости": "wis",
    "харизмы": "cha",
}


# --- Утилиты ---

def fetch_spell(spell_id: str) -> dict[str, Any]:
    """Загружает JSON заклинания по его идентификатору (с кэшем)."""
    url = f"{BASE_URL}/{spell_id}"

    cache_dir = Path("spells-cache")
    cache_file = cache_dir / f"{spell_id}.json"
    cache_dir.mkdir(parents=True, exist_ok=True)

    if cache_file.is_file():
        try:
            with cache_file.open("r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            cache_file.unlink(missing_ok=True)

    response = requests.get(url, timeout=100)
    response.raise_for_status()
    data = response.json()

    with cache_file.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

    return data


def refine_link(spell_link: str) -> str:
    if "/" in spell_link:
        return spell_link.rstrip("/").split("/")[-1]
    return spell_link


def strip_tags(text: str, rules: dict[str, tuple[str, str]] | None = None) -> str:
    """
    rules: {tag: (prefix, suffix)}
    По умолчанию для всех — ("", "")
    """
    rules = rules or {}

    def repl(m: re.Match) -> str:
        tag = m.group("tag")
        body = m.group("body") or ""
        word = body.split("|", 1)[0].strip()
        pre, suf = rules.get(tag, ("", ""))
        return f"{pre}{word}{suf}"

    return TAG_RE.sub(repl, text)


def convert_dice_ru_to_en(text: str) -> str:
    """'1к8' -> '1d8', '2К6' -> '2d6'"""
    if not text:
        return ""
    return re.sub(r'(\d+)\s*[кKkKК]\s*(\d+)', r'\1d\2', text)


def strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "")


# --- Рендер описаний (поддержка структурированных блоков) ---

def render_node(node: Any) -> str:
    """
    Рекурсивно превращает узел description в HTML.
    Поддерживает: строки, text, bold, italic, list (ul/ol), li.
    """
    if isinstance(node, str):
        # Строки верхнего уровня оборачиваем в <p>, @теги остаются
        # и обрабатываются позже через strip_tags().
        return f"<p>{node}</p>"
    
    if isinstance(node, list):
        return "".join(render_node(c) for c in node)
    
    if isinstance(node, dict):
        ntype = node.get("type")
        content = node.get("content")

        if ntype == "text":
            return html_lib.escape(str(node.get("text", "")))

        if ntype == "bold":
            inner = "".join(render_node(c) for c in (content or []))
            return f"<strong>{inner}</strong>"

        if ntype == "italic":
            inner = "".join(render_node(c) for c in (content or []))
            return f"<em>{inner}</em>"

        if ntype == "list":
            ordered = node.get("ordered", False)
            tag = "ol" if ordered else "ul"
            items_parts = []
            for c in (content or []):
                if isinstance(c, list):
                    inner = "".join(render_node(cc) for cc in c)
                    items_parts.append(f"<li>{inner}</li>")
                else:
                    items_parts.append(render_node(c))
            return f"<{tag}>{''.join(items_parts)}</{tag}>"

        if ntype == "li":
            inner = "".join(render_node(c) for c in (content or []))
            return f"<li>{inner}</li>"

        # Неизвестный тип — просто отрисуем вложенное содержимое
        if content:
            return "".join(render_node(c) for c in content)
        return ""

    # Примитивы (числа, None и т.п.)
    return html_lib.escape(str(node)) if node is not None else ""


# --- Парсеры полей ---

def parse_activation(casting_time: str) -> dict:
    ct = casting_time.lower()
    result = {"type": "action", "cost": 1, "condition": ""}

    m = re.search(r"\d+", ct)
    if m:
        result["cost"] = int(m.group())

    if "бонусн" in ct:
        result["type"] = "bonus"
        if "," in casting_time:
            result["condition"] = casting_time.split(",", 1)[-1].strip().capitalize()
    elif "реакц" in ct:
        result["type"] = "reaction"
        if "," in casting_time:
            result["condition"] = casting_time.split(",", 1)[-1].strip().capitalize()
    elif "действ" in ct:
        result["type"] = "action"
    elif "час" in ct:
        result["type"] = "hour"
    elif "мин" in ct:
        result["type"] = "minute"
    elif "сек" in ct:
        result["type"] = "second"

    return result


RANGE_UNIT_PATTERNS = [
    (r"на\s+себя", "self", None),
    (r"касан", "touch", None),
    (r"неогранич", "any", None),
    (r"видим", "sight", None),
    (r"особ", "spec", None),
    (r"(\d+)\s*фут", "ft", 1),
    (r"(\d+)\s*фт", "ft", 1),
    (r"(\d+)\s*мил", "mile", 1),
]


def parse_range(range_text: str) -> dict:
    rt = range_text.lower()
    result = {"value": None, "long": None, "units": "self"}
    for pattern, unit, grp in RANGE_UNIT_PATTERNS:
        m = re.search(pattern, rt)
        if m:
            result["units"] = unit
            if grp:
                result["value"] = int(m.group(grp))
            elif unit == "self":
                result["value"] = 0
            break
    return result


AREA_TYPES_PATTERNS = [
    (r"конус(?:е|ом|а)?\s*(?:с\s+радиусом\s+)?(\d+)", "cone"),
    (r"конус(?:е|ом|а)?\s*(?:радиусом\s+)?(\d+)", "cone"),
    (r"сфер[аыуе]\s*(?:радиусом\s+)?(\d+)", "sphere"),
    (r"в\s+(\d+)[-\s]футов(?:ой|ая|ое)?\s+сфер", "sphere"),
    (r"куб\w*\s+(?:со?\s+)?(?:[а-яё]+\s+){0,2}(\d+)", "cube"),
    (r"цилиндр[ае]?\s*(?:с\s+)?(?:радиусом\s+)?(\d+)", "cylinder"),
    (r"лини[июя]\s*(?:длиной\s+)?(\d+)", "line"),
    (r"эмана\w*\s*(?:на\s+|в\s+)?(?:радиус\w*\s+)?(\d+)", "radius"),
    (r"(\d+)[-\s]футов\w*\s+(?:эмана\w*|радиус\w*)", "radius"),
    (r"радиус\w*\s+(\d+)", "radius"),
]

def detect_target_from_description(description_text: str) -> dict | None:
    dt = description_text.lower()
    for pattern, ttype in AREA_TYPES_PATTERNS:
        for m in re.finditer(pattern, dt):
            ctx_before = dt[max(0, m.start() - 60):m.start()]
            # «свет в радиусе», «слышимый в радиусе» — не область действия
            if re.search(
                r"свет\w*|излуча\w*|освеща\w*|ярк\w*|тускл\w*|светящ\w*|слыш\w*",
                ctx_before,
            ):
                continue
            return {"value": int(m.group(1)), "width": None, "units": "ft", "type": ttype}
    return None

def parse_target(description_text: str, range_dict: dict, action_type: str) -> dict:
    area = detect_target_from_description(description_text)
    if area:
        return area

    units = range_dict.get("units")

    # Атака заклинанием всегда нацелена на существо, даже если range = "На себя" (кары)
    if action_type in ("msak", "rsak"):
        return {"value": None, "width": None, "units": "ft", "type": "creature"}

    if units == "self":
        return {"value": None, "width": None, "units": "ft", "type": ""}
    if units in ("touch", "any", "sight", "spec"):
        return {"value": None, "width": None, "units": "ft", "type": "creature"}
    if action_type in ("save", "heal"):
        return {"value": None, "width": None, "units": "ft", "type": "creature"}
    if units in ("ft", "mile"):
        dt = description_text.lower()
        if re.search(r"существ|цел[ьияе]|целей", dt):
            return {"value": None, "width": None, "units": "ft", "type": "creature"}
    return {"value": None, "width": None, "units": "ft", "type": ""}

DURATION_UNITS_PATTERNS = [
    (r"мгновен", "inst", None),
    (r"раунд", "round", 1),
    (r"мин", "minute", 1),
    (r"час", "hour", 1),
    (r"день|дн", "day", 1),
    (r"постоян|пока не рассеется", "perm", None),
    (r"особ", "spec", None),
]


def parse_duration(duration_text: str) -> dict:
    dt = duration_text.lower()
    result = {"value": None, "units": "inst"}
    for pattern, unit, grp in DURATION_UNITS_PATTERNS:
        m = re.search(pattern, dt)
        if m:
            result["units"] = unit
            if grp:
                vm = re.search(r"(\d+)", dt)
                result["value"] = vm.group(1) if vm else "1"
            break
    return result

def parse_components(raw: dict, casting_time: str, duration_text: str):
    components = {
        "vocal": False,
        "somatic": False,
        "material": False,
        "ritual": False,
        "concentration": False,
    }
    materials = {"value": "", "consumed": False, "cost": 0, "supply": 0}

    api_components = raw.get("components")
    if isinstance(api_components, dict):
        components["vocal"] = bool(
            api_components.get("verbal") or api_components.get("vocal") or api_components.get("v")
        )
        components["somatic"] = bool(
            api_components.get("somatic") or api_components.get("s")
        )

        # m / material может быть как bool, так и строкой с описанием
        m_val = api_components.get("m")
        if m_val is None:
            m_val = api_components.get("material")

        if isinstance(m_val, str):
            if m_val.strip():
                components["material"] = True
                materials["value"] = m_val.strip()
        elif m_val:
            components["material"] = True

        # fallback на явные поля с описанием (на случай других форматов API)
        if not materials["value"]:
            md = (
                api_components.get("materialDescription")
                or api_components.get("material_description")
                or ""
            )
            if isinstance(md, str) and md.strip():
                materials["value"] = md.strip()
                components["material"] = True

    elif isinstance(api_components, str):
        c = api_components.lower()
        if "в" in c:
            components["vocal"] = True
        if "с" in c:
            components["somatic"] = True
        if "м" in c:
            components["material"] = True
            mm = re.search(r"\(([^)]+)\)", api_components)
            if mm:
                materials["value"] = mm.group(1).strip()

    if "ритуал" in casting_time.lower():
        components["ritual"] = True
    if "концентрац" in duration_text.lower():
        components["concentration"] = True

    if materials["value"]:
        cost_match = re.search(
            r"стоимостью\s+(\d[\d\s]*)\s*\+?\s*зм",
            materials["value"],
            re.IGNORECASE,
        )
        if cost_match:
            materials["cost"] = int(re.sub(r"\s+", "", cost_match.group(1)))
        if "расходуется" in materials["value"].lower():
            materials["consumed"] = True
            
    return components, materials


def analyze_mechanics(
    plain_description: str,
    plain_upper: str,
    level: int,
    casting_time: str = "",
) -> dict:
    desc_lower = plain_description.lower()
    ct_lower = (casting_time or "").lower()

    result = {
        "actionType": "util",
        "damage": {"parts": [], "versatile": ""},
        "save": {"ability": "", "dc": None, "scaling": "spell"},
        "scaling": {"mode": "none", "formula": ""},
    }

    # --- Лечение: реальная формула исцеления ---
    heal_re = re.compile(
        r"(?<!не может )(?<!не )(?:восстанавлива\w*|восстановить)\s+"
        r"(?:количество\s+)?(?:хитов\s*,?\s*)?(?:равное\s+)?"
        r"(\d+)\s*[кKkK]\s*(\d+)"
        r"(\s*\+\s*(?:ваш\s+)?модификатор\w*)?",
        re.IGNORECASE,
    )
    heal_matches = list(heal_re.finditer(desc_lower))
    has_heal = bool(heal_matches)

    # --- Реальный спасбросок: цель/существо должно совершить/преуспеть ---
    save_required = False
    save_pos = None

    for m in re.finditer(
        r"должн\w*\s+(?:совершить|преуспеть\s+в|сделать)?\s*[^.]{0,40}?спасброс",
        desc_lower,
    ):
        ctx_before = desc_lower[max(0, m.start() - 60):m.start()]
        # Исключаем условные спасброски нападающего (например, Holy Aura)
        if re.search(r"нападающ|атакующ|противник", ctx_before):
            continue
        if re.search(r"уменьш\w*|сниж\w*|пониж\w*|уменьшающ\w*", ctx_before):
            continue

        save_required = True
        save_pos = m.start()
        break

    # --- Атаки заклинанием / кары ---
    attack_events: list[tuple[int, str]] = []

    for m in re.finditer(r"рукопашн\w*\s+атак\w*\s+заклинанием", desc_lower):
        attack_events.append((m.start(), "msak"))

    for m in re.finditer(r"дальнобойн\w*\s+атак\w*\s+заклинанием", desc_lower):
        attack_events.append((m.start(), "rsak"))

    # Кара после попадания рукопашным оружием/безоружным ударом
    if "рукопашн" in ct_lower and "попадан" in ct_lower:
        attack_events.append((0, "msak"))

    # Дополнительный fallback для кар: "поражённая этой атакой" и т.п.
    smite_desc = re.search(
        r"(?:поражённая\s+этой\s+атакой|поражённая\s+этим\s+броском\s+атаки|"
        r"от\s+этой\s+атаки|этой\s+атакой|этим\s+броском\s+атаки)",
        desc_lower,
    )
    if smite_desc and not any(t == "msak" for _, t in attack_events):
        attack_events.append((smite_desc.start(), "msak"))

    attack_events.sort()
    first_attack_pos = attack_events[0][0] if attack_events else None
    first_attack_type = attack_events[0][1] if attack_events else None

    # --- Выбор основного actionType ---
    if first_attack_type is not None and (
        not save_required
        or (save_pos is not None and first_attack_pos <= save_pos)
    ):
        result["actionType"] = first_attack_type
    elif save_required:
        result["actionType"] = "save"
    elif has_heal:
        result["actionType"] = "heal"
    else:
        result["actionType"] = "util"

    # --- Способность спасброска ---
    if result["actionType"] in ("save", "msak", "rsak") or save_required:
        search_from = save_pos if save_pos is not None else 0
        best_pos = len(desc_lower) + 1
        best_en = ""
        for ru, en in SAVE_ABILITIES_MAPPING.items():
            forms = (
                f"спасбросок {ru}", f"спасброске {ru}", f"спасброска {ru}",
                f"спасброску {ru}", f"спасброски {ru}", f"спасбросков {ru}",
            )
            for form in forms:
                pos = desc_lower.find(form, search_from)
                if 0 <= pos < best_pos:
                    best_pos = pos
                    best_en = en
        result["save"]["ability"] = best_en

    has_temp_hp = "временн" in desc_lower and "хит" in desc_lower

    # --- Damage / Healing dice ---
    if result["actionType"] == "heal":
        for m in heal_matches:
            dice = f"{m.group(1)}d{m.group(2)}"
            if m.group(3):
                dice += " + @mod"
            result["damage"]["parts"].append([dice, "healing"])
    else:
        seen = set()

        # Форма 1: "<кубы> [ + мод ] [прилагательное] урон(а) [тип]"
        #   "1к8 урона огнём"
        #   "1к10 колющего урона"
        #   "1к8 + 3 урона огнём"
        dmg_forward = re.compile(
            r"(\d+)\s*[кKkK]\s*(\d+)"
            r"(?P<mod>\s*\+\s*(?:\d+|(?:ваш\s+)?модификатор\w*))?"
            r"\s+"
            r"(?P<pre>(?:[а-яё]+(?:\s*,\s*|\s+(?:или|и)\s+|\s+)){0,4})?"
            r"(?:урона|уроно|урон)\s*"
            r"(?P<post>[а-яё]+(?:\s+[а-яё]+)?)?",
            re.IGNORECASE,
        )

        # Форма 2: "урон(а) <тип> [в размере] <кубы> [ + мод ]"
        #   "урон силовым полем в размере 1к8 + ваш модификатор..."
        # И форма: "урон [на] <кубы> [тип]"
        #   "урон 1к6 огнём"
        #   "урон на 1к4"
        dmg_reverse = re.compile(
            r"(?:урона|уроно|урон)\s+"
            r"(?:"
            r"(?P<rev_type>[а-яё]+(?:\s+[а-яё]+)?)\s*"
            r"(?:(?:в\s+)?размер\w*\s+)?"
            r"(?P<rev_dice>\d+)\s*[кKkK]\s*(?P<rev_d2>\d+)"
            r"(?P<rev_mod>\s*\+\s*(?:\d+|(?:ваш\s+)?модификатор\w*))?"
            r"|"
            r"(?:на\s+)?"
            r"(?P<rev_dice2>\d+)\s*[кKkK]\s*(?P<rev_d2_2>\d+)"
            r"(?P<rev_mod2>\s*\+\s*(?:\d+|(?:ваш\s+)?модификатор\w*))?"
            r"(?:\s+(?P<rev_type2>[а-яё]+(?:\s+[а-яё]+)?))?"
            r")",
            re.IGNORECASE,
        )

        def _extract_mod(mod_str: str) -> str:
            if not mod_str:
                return ""
            m = re.search(r"\+\s*(\d+)", mod_str)
            if m:
                return f" + {m.group(1)}"
            if "модификатор" in mod_str.lower():
                return " + @mod"
            return ""

        def _add_damage_part(dice: str, dtype_text: str, ctx: str) -> None:
            dmg_type = ""
            best_len = 0
            
            for ru, en in DAMAGE_TYPES_MAPPING.items():
                if ru in dtype_text and len(ru) > best_len:
                    best_len = len(ru)
                    dmg_type = en
            if not dmg_type:
                for ru, en in DAMAGE_TYPES_MAPPING.items():
                    if ru in ctx and len(ru) > best_len:
                        best_len = len(ru)
                        dmg_type = en
            key = (dice, dmg_type)
            if key in seen:
                return
            seen.add(key)
            if dmg_type:
                result["damage"]["parts"].append([dice, dmg_type])
            else:
                result["damage"]["parts"].append([dice])

        for m in dmg_forward.finditer(desc_lower):
            dice = f"{m.group(1)}d{m.group(2)}" + _extract_mod(m.group("mod") or "")
            pre = (m.group("pre") or "").strip()
            post = (m.group("post") or "").strip()
            dtype_text = f"{pre} {post}".strip()
            ctx = desc_lower[max(0, m.start() - 100):m.end() + 100]
            _add_damage_part(dice, dtype_text, ctx)

        for m in dmg_reverse.finditer(desc_lower):
            if m.group("rev_dice"):
                dtype_text = (m.group("rev_type") or "").strip()
                dice = (
                    f"{m.group('rev_dice')}d{m.group('rev_d2')}"
                    + _extract_mod(m.group("rev_mod") or "")
                )
            else:
                dtype_text = (m.group("rev_type2") or "").strip()
                dice = (
                    f"{m.group('rev_dice2')}d{m.group('rev_d2_2')}"
                    + _extract_mod(m.group("rev_mod2") or "")
                )
            ctx = desc_lower[max(0, m.start() - 100):m.end() + 100]
            _add_damage_part(dice, dtype_text, ctx)

    # Temp HP (без урона)
    if (
        result["actionType"] == "util"
        and has_temp_hp
        and not result["damage"]["parts"]
    ):
        temp_match = re.search(
            r"((?:\d+[кKkK]\d+)(?:\s*\+\s*\d+)?|\d+)\s*временн",
            desc_lower,
        )
        if temp_match:
            value = convert_dice_ru_to_en(temp_match.group(1))
            result["damage"]["parts"].append([value, "temphp"])
        if temp_match:
            result["damage"]["parts"].append([str(temp_match.group(1)), "temphp"])

    # --- Scaling (только из upper) ---
    if plain_upper:
        upper_lower = plain_upper.lower()
        scale_match = re.search(
            r"(?:увеличива[ею]тся|дополнительн\w*|достижении\s+\d+\s+уровня)"
            r".*?(\d+[кKkK]\d+)",
            upper_lower,
            re.IGNORECASE | re.DOTALL,
        )
        if scale_match:
            result["scaling"] = {
                "mode": "cantrip" if level == 0 else "level",
                "formula": convert_dice_ru_to_en(scale_match.group(1)),
            }
        else:
            result["scaling"] = {
                "mode": "cantrip" if level == 0 else "level",
                "formula": "",
            }

        # fallback для заговоров — базовый куб урона
        if (
            level == 0
            and not result["scaling"]["formula"]
            and result["damage"]["parts"]
        ):
            base = result["damage"]["parts"][0][0]
            if re.match(r"\d+d\d+", base):
                result["scaling"]["formula"] = base

    return result


def node_to_text(node: Any) -> str:
    """Рекурсивно собирает весь текст из строки или структурного узла description."""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        parts = []
        if isinstance(node.get("text"), str):
            parts.append(node["text"])
        content = node.get("content")
        if isinstance(content, list):
            parts.extend(node_to_text(c) for c in content)
        elif content is not None:
            parts.append(node_to_text(content))
        return " ".join(parts)
    if isinstance(node, list):
        return " ".join(node_to_text(c) for c in node)
    return ""

SAGE_ADVICE_RE = re.compile(
    r"(?:(?:Комментарии\s+из|Смотрите\s+также|См\.?\s*также)\s+)?"
    r"Сборник\w*\s+советов\s+мудреца",
    re.IGNORECASE,
)

def strip_sage_advice(text: str) -> str:
    if not text:
        return text
    m = SAGE_ADVICE_RE.search(text)
    if not m:
        return text
    cut = text[:m.start()]
    cut = re.sub(
        r"(?:\s*\{@br\}\s*)+"
        r"(?:\s*(?:См\.?\s*также|Смотрите\s+также)\s*)?"
        r"(?:\{@link\s*)?$",
        "",
        cut,
        flags=re.IGNORECASE,
    )
    cut = re.sub(r"[\s,;:]+$", "", cut)
    return cut
 
def build_description(raw: dict) -> tuple[str, str, str]:
    raw_desc = raw.get("description") or []

    desc_list = []
    cut_after_sage = False
    for node in raw_desc:
        if cut_after_sage:
            break
        txt = node_to_text(node)
        
        if SAGE_ADVICE_RE.search(txt):
            if isinstance(node, str):
                cleaned = strip_sage_advice(node)
                if cleaned:
                    desc_list.append(cleaned)
            cut_after_sage = True
            continue

        if "изменено эрратой" in txt:
            continue

        desc_list.append(node)

    raw_upper = raw.get("upper") or []
    upper_list = []
    for node in raw_upper:
        if isinstance(node, str):
            cleaned = strip_sage_advice(node)
            if cleaned:
                upper_list.append(cleaned)
        else:
            if "сборник советов мудреца" in node_to_text(node).lower():
                break
            upper_list.append(node)

    level = raw.get("level", 0)

    # Основное описание
    main_parts: list[str] = []
    for node in desc_list:
        main_parts.append(render_node(node))
    main_html = "".join(main_parts)

    parts = list(main_parts)

    # Апкаст
    upper_plain_parts: list[str] = []
    if upper_list:
        # Оригинальная логика склейки строк через </p><p>
        # (в API upper — почти всегда строки; на случай словарей
        # рендерим их через render_node).
        if all(isinstance(n, str) for n in upper_list):
            upper_html = ""
            for i, p in enumerate(upper_list):
                if i == 0:
                    upper_html += p
                else:
                    upper_html += f"</p><p>{p}"
            upper_html += "</p>"

            prefix = (
                "<p><strong>Улучшение заговора.</strong> "
                if level == 0
                else "<p><strong>Накладывание более высокой ячейкой.</strong> "
            )
            parts.append(prefix + upper_html)
            upper_plain_parts.extend(upper_list)
        else:
            # Смешанный/структурированный апкаст
            prefix_plain = (
                "Улучшение заговора."
                if level == 0
                else "Накладывание более высокой ячейкой."
            )
            parts.append(f"<p><strong>{prefix_plain}</strong></p>")
            for node in upper_list:
                parts.append(render_node(node))
                if isinstance(node, str):
                    upper_plain_parts.append(node)
                else:
                    upper_plain_parts.append(strip_html(render_node(node)))

    html_text = "".join(parts)

    rules = {
        "glossary": ("<em>", "</em>"),
        "roll": ("", ""),
        "b": ("<strong>", "</strong>"),
        "i": ("<em>", "</em>"),
        "br": (" ", ""),
        "hit": ("", ""),
        "dc": ("", ""),
        "damage": ("", ""),
        "dice": ("", ""),
        "chance": ("", ""),
        "recharge": ("", ""),
        "atk": ("", ""),
        "h": ("", ""),
        "note": ("", ""),
        "skill": ("", ""),
        "action": ("", ""),
        "condition": ("", ""),
        "spell": ("<em><strong>", "</strong></em>"),
        "item": ("", ""),
        "creature": ("", ""),
        "filter": ("", ""),
        "link": ("", ""),
    }

    stripped = strip_tags(html_text, rules)
    main_stripped = strip_tags(main_html, rules)
    plain_main = strip_html(main_stripped)

    upper_plain = " ".join(upper_plain_parts) if upper_plain_parts else ""
    if upper_plain:
        upper_plain = strip_tags(upper_plain, rules)

    return stripped, upper_plain, plain_main


def build_spell(raw: dict) -> dict:
    ru_name = (raw.get("name") or {}).get("rus", "Неизвестно")
    en_name = (raw.get("name") or {}).get("eng", "Unknown")

    spell = {
        "name": f"{ru_name} [{en_name}]",
        "type": "spell",
        "system": {},
        "classes": [],
    }

    sys = spell["system"]

    # --- Описание ---
    desc_html, upper_plain, plain_main = build_description(raw)
    sys["description"] = {"value": desc_html}

    # --- Источник ---
    source = raw.get("source") or {}
    src_name = source.get("name") or {}
    book = src_name.get("label") if isinstance(src_name, dict) else src_name
    sys["source"] = {"book": book or "PHB", "rules": "2024"}

    # --- Уровень, школа ---
    sys["level"] = raw.get("level", 0)
    sys["school"] = SCHOOL_MAPPING.get(raw.get("school"), "")

    # --- Активация ---
    casting_time = raw.get("castingTime", "1 действие")
    sys["activation"] = parse_activation(casting_time)

    # --- Дистанция ---
    range_text = raw.get("range", "На себя")
    rng = parse_range(range_text)
    sys["range"] = rng

    # --- Длительность ---
    duration_text = raw.get("duration", "Мгновенная")
    sys["duration"] = parse_duration(duration_text)

    # --- Компоненты ---
    components, materials = parse_components(raw, casting_time, duration_text)
    sys["components"] = components
    sys["materials"] = materials

    # --- Механика (только основное описание; upper — только для scaling) ---
    mech = analyze_mechanics(plain_main, upper_plain, sys["level"], casting_time)
    sys["actionType"] = mech["actionType"]
    sys["damage"] = mech["damage"]
    sys["save"] = mech["save"]
    sys["scaling"] = mech["scaling"]

    # --- Цель ---
    sys["target"] = parse_target(plain_main, rng, mech["actionType"])

    # --- Служебные поля Foundry ---
    sys["uses"] = {"value": 0, "max": "0", "per": ""}
    sys["consume"] = {"type": "", "target": "", "amount": None}
    sys["ability"] = ""
    sys["critical"] = {"threshold": None, "damage": None}
    sys["formula"] = ""

    if sys["level"] == 0:
        sys["preparation"] = {"mode": "always", "prepared": True}
    else:
        sys["preparation"] = {"mode": "prepared", "prepared": False}

    # --- Классы: только стандартные ---
    classes_list = (raw.get("affiliation") or {}).get("classes") or []
    for cls in classes_list:
        url = cls.get("url", "")
        cls_id = url.split("-")[0] if url else ""
        if cls_id in STANDARD_CLASS_IDS and cls_id not in spell["classes"]:
            spell["classes"].append(cls_id)

    return spell


# --- CLI ---

def main():
    parser = argparse.ArgumentParser(
        description="TTG Club API -> LSS JSON: полный конвертер заклинаний."
    )

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-s", "--spell", help="URL заклинания или его ID")
    group.add_argument("-f", "--file", help="Файл со списком URL/ID (по одному в строке)")

    parser.add_argument(
        "-o", "--output", default=".", help="Директория для сохранения"
    )
    parser.add_argument(
        "-fmt", "--format",
        choices=["lss", "json-array"],
        default="lss",
        help="lss — по одному файлу на заклинание, json-array — всё в один файл",
    )

    args = parser.parse_args()

    if args.spell:
        spells = [args.spell]
    else:
        if not Path(args.file).is_file():
            print(f"Файл не найден: {args.file}")
            return
        with open(args.file, "r", encoding="utf-8") as f:
            spells = [line.strip() for line in f if line.strip()]

    print(f"Обработка {len(spells)} заклинаний...\n")

    all_spells = []
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    for i, link in enumerate(spells, 1):
        print(f"[{i}/{len(spells)}] {link}")
        try:
            spell_id = refine_link(link)
            raw = fetch_spell(spell_id)
            spell_data = build_spell(raw)
            all_spells.append(spell_data)

            if args.format == "lss":
                safe_name = re.sub(
                    r'[<>:"/\\|?*]', "-", (raw.get("name") or {}).get("rus", spell_id)
                )
                out_file = output_dir / f"{safe_name}_LSS.json"
                with open(out_file, "w", encoding="utf-8") as f:
                    json.dump([spell_data], f, ensure_ascii=False, indent=2)
                print(f"  -> {out_file}")
        except Exception as e:
            print(f"  ОШИБКА: {e}")

    if args.format == "json-array" and all_spells:
        out_file = output_dir / "all_spells_LSS.json"
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(all_spells, f, ensure_ascii=False, indent=2)
        print(f"\nСохранено {len(all_spells)} заклинаний в {out_file}")


if __name__ == "__main__":
    main()