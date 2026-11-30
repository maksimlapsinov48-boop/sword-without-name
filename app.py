
import os
import json
import sqlite3
import secrets
from functools import wraps
from pathlib import Path

from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, abort, send_from_directory
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


# =========================================================
# НАСТРОЙКИ
# =========================================================

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", DATA_DIR / "uploads"))
DB_PATH = Path(os.environ.get("DATABASE_PATH", DATA_DIR / "chronicles.sqlite3"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "dev-only-change-this-secret"
)

app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
app.config["UPLOAD_FOLDER"] = str(UPLOAD_DIR)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}


# =========================================================
# РАЗДЕЛЫ САЙТА
# =========================================================

SECTIONS = {
    "characters": {"title": "Персонажи", "icon": "♙"},
    "npcs": {"title": "NPC", "icon": "♟"},
    "monsters": {"title": "Монстры", "icon": "☠"},
    "maps": {"title": "Карты", "icon": "⌖"},
    "loot": {"title": "Лут", "icon": "◇"},
    "artifacts": {"title": "Артефакты", "icon": "✧"},
}


# =========================================================
# ОСНОВНЫЕ ПОЛЯ ЗАПИСЕЙ
# =========================================================

FIELD_LABELS = {
    "characters": [
        ("race", "Раса"),
        ("character_class", "Класс"),
        ("level", "Уровень"),
        ("hp", "ХП"),
        ("ac", "КЗ"),
        ("status", "Статус"),
        ("strength", "Сила"),
        ("dexterity", "Ловкость"),
        ("constitution", "Телосложение"),
        ("intelligence", "Интеллект"),
        ("wisdom", "Мудрость"),
        ("charisma", "Харизма"),
    ],

    "npcs": [
        ("age", "Возраст"),
        ("meeting_place", "Место встречи"),
        ("personality", "Характер"),
        ("loyalty", "Лояльность"),
        ("forbidden_topics", "Запрещённые темы"),
    ],

    "monsters": [
        ("ac", "КЗ"),
        ("hp", "ХП"),
        ("level", "Уровень"),
        ("weapon", "Оружие"),
        ("weaknesses", "Слабости"),
        ("resistances", "Сопротивления"),
        ("immunities", "Невосприимчивости"),
    ],

    "maps": [
        ("location", "Расположение"),
        ("map_type", "Тип карты"),
    ],

    "loot": [
        ("owner", "Владелец"),
        ("effect", "Эффект"),
    ],

    "artifacts": [
        ("owner", "Владелец"),
        ("effect", "Эффект"),
        ("condition", "Состояние"),
    ],
}


# =========================================================
# СПАСБРОСКИ И НАВЫКИ D&D
# =========================================================

CHARACTER_SAVES = [
    ("save_str", "Сила"),
    ("save_dex", "Ловкость"),
    ("save_con", "Телосложение"),
    ("save_int", "Интеллект"),
    ("save_wis", "Мудрость"),
    ("save_cha", "Харизма"),
]

CHARACTER_SKILLS = [
    ("acrobatics", "Акробатика", "dexterity"),
    ("animal_handling", "Уход за животными", "wisdom"),
    ("arcana", "Магия", "intelligence"),
    ("athletics", "Атлетика", "strength"),
    ("deception", "Обман", "charisma"),
    ("history", "История", "intelligence"),
    ("insight", "Проницательность", "wisdom"),
    ("intimidation", "Запугивание", "charisma"),
    ("investigation", "Расследование", "intelligence"),
    ("medicine", "Медицина", "wisdom"),
    ("nature", "Природа", "intelligence"),
    ("perception", "Внимательность", "wisdom"),
    ("performance", "Выступление", "charisma"),
    ("persuasion", "Убеждение", "charisma"),
    ("religion", "Религия", "intelligence"),
    ("sleight_of_hand", "Ловкость рук", "dexterity"),
    ("stealth", "Скрытность", "dexterity"),
    ("survival", "Выживание", "wisdom"),
]

SPELLCASTING_ABILITIES = {
    "intelligence": "Интеллект",
    "wisdom": "Мудрость",
    "charisma": "Харизма",
}


# =========================================================
# БАЗА ДАННЫХ
# =========================================================

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                section TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT DEFAULT '',
                description TEXT DEFAULT '',
                image TEXT DEFAULT '',
                fields TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)

        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get(
            "ADMIN_PASSWORD",
            "change-this-password"
        )

        existing = db.execute(
            "SELECT id FROM admins WHERE username = ?",
            (username,)
        ).fetchone()

        if not existing:
            db.execute(
                """
                INSERT INTO admins (username, password_hash)
                VALUES (?, ?)
                """,
                (username, generate_password_hash(password))
            )


init_db()


# =========================================================
# АВТОРИЗАЦИЯ
# =========================================================

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(
                url_for("login", next=request.path)
            )
        return fn(*args, **kwargs)

    return wrapper


# =========================================================
# ЗАГРУЗКА ИЗОБРАЖЕНИЙ
# =========================================================

def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# =========================================================
# СОХРАНЕНИЕ ПОЛЕЙ СТАТЬИ
# =========================================================

def article_fields(section, form):
    values = {}

    # Стандартные поля выбранного раздела
    for key, label in FIELD_LABELS.get(section, []):
        values[key] = form.get(key, "").strip()

    # Дополнительные поля персонажа
    if section == "characters":

        # Бонус мастерства рассчитывается автоматически
        values["proficiency_bonus"] = ""

        # Владение спасбросками
        for key, label in CHARACTER_SAVES:
            values[key] = (
                "1" if form.get(key) == "on" else ""
            )

        # Владение навыками
        for key, label, ability in CHARACTER_SKILLS:
            values["skill_" + key] = (
                "1" if form.get("skill_" + key) == "on" else ""
            )

        # Оружие, броня, имущество
        extra_fields = [
            "weapon_name",
            "weapon_attack_bonus",
            "weapon_damage",
            "weapon_notes",
            "armor_name",
            "shield",
            "gold",
            "carried_weight",
            "inventory",
            "spells",
            "spellcasting_ability",
        ]

        for key in extra_fields:
            values[key] = form.get(key, "").strip()

        # Ячейки заклинаний с 1-го по 9-й круг
        for level in range(1, 10):
            key = f"spell_slot_{level}"
            values[key] = form.get(key, "").strip()

    return json.dumps(values, ensure_ascii=False)


# =========================================================
# ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ШАБЛОНОВ
# =========================================================

@app.context_processor
def inject_globals():
    return {
        "SECTIONS": SECTIONS,
        "is_admin": bool(session.get("admin_id")),
    }


# =========================================================
# ГЛАВНАЯ СТРАНИЦА
# =========================================================

@app.route("/")
def index():
    q = request.args.get("q", "").strip()
    selected = request.args.get("section", "")

    sql = "SELECT * FROM articles WHERE 1=1"
    params = []

    if selected in SECTIONS:
        sql += " AND section = ?"
        params.append(selected)

    if q:
        sql += """
            AND (
                title LIKE ?
                OR summary LIKE ?
                OR description LIKE ?
            )
        """
        params.extend([f"%{q}%"] * 3)

    sql += " ORDER BY updated_at DESC, id DESC"

    with get_db() as db:
        articles = db.execute(sql, params).fetchall()

        counts = {
            key: db.execute(
                "SELECT COUNT(*) FROM articles WHERE section = ?",
                (key,)
            ).fetchone()[0]
            for key in SECTIONS
        }

    return render_template(
        "index.html",
        articles=articles,
        counts=counts,
        q=q,
        selected=selected,
    )


# =========================================================
# СТРАНИЦА ОТДЕЛЬНОЙ СТАТЬИ
# =========================================================

@app.route("/article/<int:article_id>")
def article(article_id):

    with get_db() as db:
        item = db.execute(
            "SELECT * FROM articles WHERE id = ?",
            (article_id,)
        ).fetchone()

    if not item:
        abort(404)

    data = dict(item)

    try:
        data["fields"] = json.loads(data["fields"] or "{}")
    except (ValueError, TypeError):
        data["fields"] = {}

    labels = dict(
        FIELD_LABELS.get(data["section"], [])
    )

    character = None

    # Переменные заклинаний
    spell_save_dc = None
    spell_attack_bonus = None
    spellcasting_label = ""
    spell_slots = []

    if data["section"] == "characters":

        ability_keys = [
            "strength",
            "dexterity",
            "constitution",
            "intelligence",
            "wisdom",
            "charisma",
        ]

        abilities = {}

        # Расчёт характеристик и модификаторов
        for key in ability_keys:
            try:
                score = int(data["fields"].get(key) or 10)
            except (TypeError, ValueError):
                score = 10

            abilities[key] = {
                "score": score,
                "modifier": (score - 10) // 2,
            }

        # Уровень персонажа
        try:
            level = max(
                1,
                min(20, int(data["fields"].get("level") or 1))
            )
        except (TypeError, ValueError):
            level = 1

        # Бонус мастерства D&D 5e
        proficiency = 2 + (level - 1) // 4

        # Спасброски
        saves = []

        save_abilities = {
            "save_str": "strength",
            "save_dex": "dexterity",
            "save_con": "constitution",
            "save_int": "intelligence",
            "save_wis": "wisdom",
            "save_cha": "charisma",
        }

        for key, label in CHARACTER_SAVES:
            ability_key = save_abilities[key]

            trained = bool(
                data["fields"].get(key)
            )

            bonus = (
                abilities[ability_key]["modifier"]
                + (proficiency if trained else 0)
            )

            saves.append({
                "label": label,
                "bonus": bonus,
                "trained": trained,
            })

        # Навыки
        skills = []

        for key, label, ability_key in CHARACTER_SKILLS:
            trained = bool(
                data["fields"].get("skill_" + key)
            )

            bonus = (
                abilities[ability_key]["modifier"]
                + (proficiency if trained else 0)
            )

            skills.append({
                "label": label,
                "ability": ability_key,
                "bonus": bonus,
                "trained": trained,
            })

        character = {
            "abilities": abilities,
            "proficiency": proficiency,
            "saves": saves,
            "skills": skills,
            "level": level,
        }

        # Расчёт характеристик заклинаний
        spell_ability = data["fields"].get(
            "spellcasting_ability", ""
        )

        spell_modifier = abilities.get(
            spell_ability, {}
        ).get("modifier", 0)

        if spell_ability in SPELLCASTING_ABILITIES:

            spell_save_dc = (
                8 + proficiency + spell_modifier
            )

            spell_attack_bonus = (
                proficiency + spell_modifier
            )

            spellcasting_label = SPELLCASTING_ABILITIES[
                spell_ability
            ]

        # Ячейки заклинаний
        for level in range(1, 10):
            count = data["fields"].get(
                f"spell_slot_{level}", ""
            )

            if count:
                spell_slots.append({
                    "level": level,
                    "count": count,
                })

    return render_template(
        "article.html",
        item=data,
        labels=labels,
        character=character,
        spell_save_dc=spell_save_dc,
        spell_attack_bonus=spell_attack_bonus,
        spellcasting_label=spellcasting_label,
        spell_slots=spell_slots,
    )


# =========================================================
# ВХОД АДМИНИСТРАТОРА
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        with get_db() as db:
            admin = db.execute(
                "SELECT * FROM admins WHERE username = ?",
                (username,)
            ).fetchone()

        if admin and check_password_hash(
            admin["password_hash"], password
        ):

            session.clear()
            session["admin_id"] = admin["id"]
            session["username"] = admin["username"]

            return redirect(
                request.args.get("next") or url_for("index")
            )

        flash(
            "Неверный логин или пароль.",
            "error"
        )

    return render_template("login.html")


# =========================================================
# ВЫХОД АДМИНИСТРАТОРА
# =========================================================

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


# =========================================================
# СОЗДАНИЕ НОВОЙ СТАТЬИ
# =========================================================

@app.route(
    "/admin/new/<section>",
    methods=["GET", "POST"]
)
@admin_required
def new_article(section):

    if section not in SECTIONS:
        abort(404)

    if request.method == "POST":

        title = request.form.get(
            "title", ""
        ).strip()

        if not title:
            flash(
                "Укажи название статьи.",
                "error"
            )

            return render_template(
                "editor.html",
                item=None,
                section=section,
                labels=FIELD_LABELS[section],
                character_saves=CHARACTER_SAVES,
                character_skills=CHARACTER_SKILLS,
            )

        image_name = ""
        upload = request.files.get("image")

        if (
            upload
            and upload.filename
            and allowed_file(upload.filename)
        ):
            image_name = (
                secrets.token_hex(8)
                + "_"
                + secure_filename(upload.filename)
            )

            upload.save(UPLOAD_DIR / image_name)

        with get_db() as db:

            cur = db.execute(
                """
                INSERT INTO articles (
                    section,
                    title,
                    summary,
                    description,
                    image,
                    fields
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    section,
                    title,
                    request.form.get("summary", "").strip(),
                    request.form.get("description", "").strip(),
                    image_name,
                    article_fields(section, request.form),
                )
            )

            article_id = cur.lastrowid

        flash(
            "Статья опубликована.",
            "success"
        )

        return redirect(
            url_for("article", article_id=article_id)
        )

    return render_template(
        "editor.html",
        item=None,
        section=section,
        labels=FIELD_LABELS[section],
        character_saves=CHARACTER_SAVES,
        character_skills=CHARACTER_SKILLS,
    )


# =========================================================
# РЕДАКТИРОВАНИЕ СТАТЬИ
# =========================================================

@app.route(
    "/admin/edit/<int:article_id>",
    methods=["GET", "POST"]
)
@admin_required
def edit_article(article_id):

    with get_db() as db:
        item = db.execute(
            "SELECT * FROM articles WHERE id = ?",
            (article_id,)
        ).fetchone()

    if not item:
        abort(404)

    try:
        fields = json.loads(
            item["fields"] or "{}"
        )
    except (ValueError, TypeError):
        fields = {}

    if request.method == "POST":

        title = request.form.get(
            "title", ""
        ).strip()

        if not title:
            flash(
                "Название не может быть пустым.",
                "error"
            )

            return redirect(
                url_for(
                    "edit_article",
                    article_id=article_id
                )
            )

        image_name = item["image"]

        upload = request.files.get("image")

        if (
            upload
            and upload.filename
            and allowed_file(upload.filename)
        ):

            image_name = (
                secrets.token_hex(8)
                + "_"
                + secure_filename(upload.filename)
            )

            upload.save(UPLOAD_DIR / image_name)

        with get_db() as db:

            db.execute(
                """
                UPDATE articles
                SET
                    title = ?,
                    summary = ?,
                    description = ?,
                    image = ?,
                    fields = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    title,
                    request.form.get("summary", "").strip(),
                    request.form.get("description", "").strip(),
                    image_name,
                    article_fields(
                        item["section"],
                        request.form
                    ),
                    article_id,
                )
            )

        flash(
            "Изменения сохранены.",
            "success"
        )

        return redirect(
            url_for(
                "article",
                article_id=article_id
            )
        )

    return render_template(
        "editor.html",
        item=dict(item),
        section=item["section"],
        labels=FIELD_LABELS[item["section"]],
        fields=fields,
        character_saves=CHARACTER_SAVES,
        character_skills=CHARACTER_SKILLS,
    )


# =========================================================
# УДАЛЕНИЕ СТАТЬИ
# =========================================================

@app.route(
    "/admin/delete/<int:article_id>",
    methods=["POST"]
)
@admin_required
def delete_article(article_id):

    with get_db() as db:

        item = db.execute(
            "SELECT image FROM articles WHERE id = ?",
            (article_id,)
        ).fetchone()

        if item:

            db.execute(
                "DELETE FROM articles WHERE id = ?",
                (article_id,)
            )

            if item["image"]:
                try:
                    (
                        UPLOAD_DIR / item["image"]
                    ).unlink(missing_ok=True)

                except OSError:
                    pass

    flash(
        "Статья удалена.",
        "success"
    )

    return redirect(url_for("index"))


# =========================================================
# ОТДАЧА ЗАГРУЖЕННЫХ ИЗОБРАЖЕНИЙ
# =========================================================

@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(
        UPLOAD_DIR,
        filename
    )


# =========================================================
# СТРАНИЦА 404
# =========================================================

@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


# =========================================================
# ЗАПУСК
# =========================================================

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", 5000)),
        debug=True
    )
