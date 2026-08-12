import hashlib
import math
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import ezdxf
import matplotlib.pyplot as plt
import streamlit as st
import trimesh
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas

BASE_DIR = Path(__file__).resolve().parent
STYLES_CSS = (BASE_DIR / "styles.css").read_text(encoding="utf-8")
DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "solidmetrispeixo"

st.set_page_config(page_title="SolidMetrics", page_icon="🧊", layout="wide")
st.markdown(f"<style>{STYLES_CSS}</style>", unsafe_allow_html=True)


class BudgetPDFGenerator:
    @staticmethod
    def generate_quote_pdf(title, filename, service_type, details, cost, final_price, output_dir=None, source_path=None, primitives=None):
        base_name = os.path.splitext(os.path.basename(filename or "orcamento"))[0]
        safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in base_name)
        if not safe_name:
            safe_name = "orcamento"

        export_dir = output_dir or os.path.join(DatabaseManager.BASE_DIR, "pdf_orcamentos")
        os.makedirs(export_dir, exist_ok=True)
        output_path = os.path.join(export_dir, f"{safe_name}_{service_type.lower().replace(' ', '_')}.pdf")

        c = pdf_canvas.Canvas(output_path, pagesize=letter)
        width, height = letter

        c.setFillColor(colors.HexColor("#0f172a"))
        c.setFont("Helvetica-Bold", 18)
        c.drawString(40, height - 40, title)
        c.setFont("Helvetica", 10)
        c.setFillColor(colors.HexColor("#64748b"))
        c.drawString(40, height - 60, f"Serviço: {service_type}")
        c.drawString(40, height - 76, f"Arquivo base: {os.path.basename(filename) if filename else 'Não informado'}")
        if source_path:
            c.drawString(40, height - 92, f"Origem do arquivo: {os.path.basename(source_path)}")

        c.setFillColor(colors.HexColor("#111827"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, height - 120, "Resumo do orçamento")
        c.setFont("Helvetica", 10)
        c.drawString(40, height - 140, f"Custo base: R$ {cost:.2f}")
        c.drawString(40, height - 156, f"Preço final: R$ {final_price:.2f}")

        if details:
            text = c.beginText(40, height - 190)
            text.setFont("Helvetica", 10)
            for line in details.splitlines():
                text.textLine(line[:120])
            c.drawText(text)

        if primitives:
            c.setFont("Helvetica-Bold", 11)
            c.setFillColor(colors.HexColor("#111827"))
            c.drawString(40, height - 300, "Vista vetorial do desenho")
            frame_x = 40
            frame_y = height - 420
            frame_w = 250
            frame_h = 180
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.rect(frame_x, frame_y, frame_w, frame_h)
            c.stroke()
            BudgetPDFGenerator._draw_primitives(c, primitives, frame_x + 20, frame_y + 20, frame_w - 40, frame_h - 40)

        c.setFont("Helvetica-Oblique", 9)
        c.setFillColor(colors.HexColor("#64748b"))
        c.drawString(40, 40, f"Gerado automaticamente em {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")
        c.save()
        return output_path

    @staticmethod
    def _draw_primitives(canvas, primitives, x, y, width, height):
        if not primitives:
            return

        all_points = []
        for prim in primitives:
            ptype = prim.get("type")
            if ptype == "LINE":
                all_points.extend([prim.get("p1", (0, 0)), prim.get("p2", (0, 0))])
            elif ptype in {"LWPOLYLINE", "SPLINE"}:
                all_points.extend(prim.get("points", []))
            elif ptype == "CIRCLE":
                all_points.append(prim.get("center", (0, 0)))
            elif ptype == "ARC":
                all_points.append(prim.get("center", (0, 0)))

        if not all_points:
            return

        xs = [float(p[0]) for p in all_points]
        ys = [float(p[1]) for p in all_points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max_x - min_x if max_x != min_x else 1.0
        span_y = max_y - min_y if max_y != min_y else 1.0
        scale = min((width - 10) / span_x, (height - 10) / span_y) if span_x and span_y else 1.0

        def transform(points):
            out = []
            for px, py in points:
                tx = x + 5 + (px - min_x) * scale
                ty = y + height - 5 - (py - min_y) * scale
                out.append((tx, ty))
            return out

        canvas.setStrokeColor(colors.HexColor("#0f172a"))
        canvas.setLineWidth(0.6)

        for prim in primitives:
            ptype = prim.get("type")
            if ptype == "LINE":
                p1 = prim.get("p1", (0, 0))
                p2 = prim.get("p2", (0, 0))
                mapped_p1 = transform([p1])[0]
                mapped_p2 = transform([p2])[0]
                canvas.line(mapped_p1[0], mapped_p1[1], mapped_p2[0], mapped_p2[1])
            elif ptype in {"LWPOLYLINE", "SPLINE"}:
                pts = transform(prim.get("points", []))
                for idx in range(1, len(pts)):
                    px0, py0 = pts[idx - 1]
                    px1, py1 = pts[idx]
                    canvas.line(px0, py0, px1, py1)
            elif ptype == "CIRCLE":
                center = prim.get("center", (0, 0))
                radius = float(prim.get("radius", 0))
                if radius <= 0:
                    continue
                mapped_center = transform([center])[0]
                canvas.circle(mapped_center[0], mapped_center[1], radius * scale)
            elif ptype == "ARC":
                center = prim.get("center", (0, 0))
                radius = float(prim.get("radius", 0))
                sa = float(prim.get("start_angle", 0))
                ea = float(prim.get("end_angle", 0))
                if radius <= 0:
                    continue
                mapped_center = transform([center])[0]
                extent = ea - sa
                if extent <= 0:
                    extent += 360
                mapped_radius = radius * scale
                canvas.arc(mapped_center[0] - mapped_radius, mapped_center[1] - mapped_radius, mapped_center[0] + mapped_radius, mapped_center[1] + mapped_radius, startAng=-sa, extent=-extent)


class DatabaseManager:
    BASE_DIR = str(BASE_DIR)
    LEGACY_DB_NAME = os.path.join(BASE_DIR, "solidmetrics.db")
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SolidMetrics")
    DB_NAME = os.path.join(DATA_DIR, "solidmetrics.db")

    @classmethod
    def init_db(cls):
        import stat
        import subprocess

        os.makedirs(cls.DATA_DIR, exist_ok=True)
        if not os.path.exists(cls.DB_NAME) and os.path.exists(cls.LEGACY_DB_NAME):
            try:
                shutil.copy2(cls.LEGACY_DB_NAME, cls.DB_NAME)
                try:
                    os.chmod(cls.DB_NAME, stat.S_IWRITE | stat.S_IREAD)
                except Exception:
                    pass
                try:
                    user = os.environ.get("USERNAME") or os.environ.get("USER")
                    if user:
                        subprocess.run(["icacls", cls.DB_NAME, "/grant", f"{user}:(M)"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass
            except Exception:
                pass

        try:
            os.chmod(cls.DATA_DIR, stat.S_IWRITE | stat.S_IREAD)
        except Exception:
            pass

        with sqlite3.connect(cls.DB_NAME, timeout=30) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    is_admin INTEGER DEFAULT 0
                )
            """)
            try:
                cursor.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS quotes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    client_id INTEGER,
                    tipo TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    detalhes TEXT,
                    custo_energia REAL,
                    preco_final REAL,
                    data_criacao TEXT,
                    pdf_path TEXT,
                    FOREIGN KEY (username) REFERENCES users (username)
                )
            """)
            try:
                cursor.execute("ALTER TABLE quotes ADD COLUMN pdf_path TEXT")
            except sqlite3.OperationalError:
                pass
            try:
                cursor.execute("ALTER TABLE quotes ADD COLUMN client_id INTEGER")
            except sqlite3.OperationalError:
                pass

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS clients (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    nome_cliente TEXT NOT NULL,
                    contato TEXT,
                    servico_feito TEXT NOT NULL,
                    valor_cobrado REAL NOT NULL,
                    status TEXT NOT NULL,
                    data_registro TEXT NOT NULL,
                    FOREIGN KEY (username) REFERENCES users (username)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS client_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    nome_cliente TEXT NOT NULL,
                    contato TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE (username, nome_cliente),
                    FOREIGN KEY (username) REFERENCES users (username)
                )
            """)
            cursor.execute("""
                INSERT OR IGNORE INTO client_profiles (username, nome_cliente, contato, created_at)
                SELECT username, nome_cliente, MAX(contato), MIN(data_registro)
                FROM clients
                GROUP BY username, nome_cliente
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS materials (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    nome_material TEXT NOT NULL,
                    custo_unitario REAL NOT NULL,
                    unidade_medida TEXT NOT NULL,
                    data_registro TEXT NOT NULL,
                    FOREIGN KEY (username) REFERENCES users (username)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS machines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    nome_maquina TEXT NOT NULL,
                    tipo_maquina TEXT NOT NULL,
                    custo_hora REAL NOT NULL,
                    potencia_ou_area TEXT,
                    data_registro TEXT NOT NULL,
                    FOREIGN KEY (username) REFERENCES users (username)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_settings (
                    username TEXT PRIMARY KEY,
                    moeda TEXT DEFAULT 'R$',
                    taxa_imposto REAL DEFAULT 0.0,
                    margem_padrao REAL DEFAULT 100.0,
                    notificacoes INTEGER DEFAULT 1,
                    tema TEXT DEFAULT 'Light',
                    updated_at TEXT,
                    FOREIGN KEY (username) REFERENCES users (username)
                )
            """)
            try:
                cursor.execute("ALTER TABLE user_settings ADD COLUMN tema TEXT DEFAULT 'Light'")
            except sqlite3.OperationalError:
                pass
            try:
                cursor.execute("ALTER TABLE user_settings ADD COLUMN updated_at TEXT")
            except sqlite3.OperationalError:
                pass

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_activity_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    evento TEXT NOT NULL,
                    data_hora TEXT NOT NULL
                )
            """)
            cursor.execute("SELECT COUNT(*) FROM users WHERE username = ?", (DEFAULT_ADMIN_USERNAME,))
            admin_exists = cursor.fetchone()[0] > 0
            if not admin_exists:
                cursor.execute(
                    "INSERT INTO users (username, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)",
                    (DEFAULT_ADMIN_USERNAME, cls.hash_password(DEFAULT_ADMIN_PASSWORD), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 1),
                )
            else:
                cursor.execute(
                    "UPDATE users SET password_hash = ?, is_admin = 1 WHERE username = ?",
                    (cls.hash_password(DEFAULT_ADMIN_PASSWORD), DEFAULT_ADMIN_USERNAME),
                )
            cursor.execute("SELECT COUNT(*) FROM user_settings WHERE username = ?", (DEFAULT_ADMIN_USERNAME,))
            if cursor.fetchone()[0] == 0:
                cursor.execute(
                    "INSERT INTO user_settings (username, moeda, taxa_imposto, margem_padrao, notificacoes, tema, updated_at) VALUES (?, 'R$', 0.0, 100.0, 1, 'Light', ?)",
                    (DEFAULT_ADMIN_USERNAME, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                )
            cls.log_activity(DEFAULT_ADMIN_USERNAME, "CONTA_CRIADA_PADRAO")
            conn.commit()

    @staticmethod
    def hash_password(password: str) -> str:
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    @classmethod
    def log_activity(cls, username: str, evento: str):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO user_activity_logs (username, evento, data_hora) VALUES (?, ?, ?)", (username, evento, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
        except Exception:
            pass

    @classmethod
    def register_user(cls, username, password):
        if not username or not password:
            return False, "Usuário e senha não podem estar vazios."
        try:
            with sqlite3.connect(cls.DB_NAME, timeout=30) as conn:
                cursor = conn.cursor()
                pwd_hash = cls.hash_password(password)
                data_criacao = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cursor.execute("SELECT COUNT(*) FROM users")
                is_first = cursor.fetchone()[0] == 0
                is_admin = 1 if is_first else 0
                cursor.execute("INSERT INTO users (username, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)", (username, pwd_hash, data_criacao, is_admin))
                cursor.execute("INSERT OR IGNORE INTO user_settings (username, moeda, taxa_imposto, margem_padrao, notificacoes, tema, updated_at) VALUES (?, 'R$', 0.0, 100.0, 1, 'Light', ?)", (username, data_criacao))
                conn.commit()
                cls.log_activity(username, "CONTA_CRIADA")
                return True, "Usuário cadastrado com sucesso!"
        except sqlite3.IntegrityError:
            return False, "Nome de usuário já existe."
        except Exception as exc:
            return False, f"Erro ao cadastrar: {exc}"

    @classmethod
    def login_user(cls, username, password):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            pwd_hash = cls.hash_password(password)
            cursor.execute("SELECT is_admin FROM users WHERE username = ? AND password_hash = ?", (username, pwd_hash))
            user = cursor.fetchone()
        if user:
            cls.log_activity(username, "LOGIN_SUCESSO")
            return True, {"is_admin": bool(user[0])}
        if username:
            cls.log_activity(username, "LOGIN_FALHOU")
        return False, "Usuário ou senha incorretos."

    @classmethod
    def get_user_settings(cls, username):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT moeda, taxa_imposto, margem_padrao, notificacoes, tema FROM user_settings WHERE username = ?", (username,))
            row = cursor.fetchone()
            if row:
                return {"moeda": row[0], "taxa_imposto": row[1], "margem_padrao": row[2], "notificacoes": bool(row[3]), "tema": row[4] if row[4] else "Light"}
        return {"moeda": "R$", "taxa_imposto": 0.0, "margem_padrao": 100.0, "notificacoes": True, "tema": "Light"}

    @classmethod
    def save_user_settings(cls, username, moeda, taxa_imposto, margem_padrao, notificacoes, tema):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO user_settings (username, moeda, taxa_imposto, margem_padrao, notificacoes, tema, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(username) DO UPDATE SET
                        moeda = excluded.moeda,
                        taxa_imposto = excluded.taxa_imposto,
                        margem_padrao = excluded.margem_padrao,
                        notificacoes = excluded.notificacoes,
                        tema = excluded.tema,
                        updated_at = excluded.updated_at
                """, (username, moeda, taxa_imposto, margem_padrao, 1 if notificacoes else 0, tema, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            cls.log_activity(username, "CONFIGURACOES_ATUALIZADAS")
            return True, "Configurações salvas com sucesso!"
        except Exception as exc:
            return False, f"Erro ao salvar configurações: {exc}"

    @classmethod
    def save_quote(cls, username, client_id, tipo, filename, detalhes, custo_energia, preco_final, pdf_path=None):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            data_atual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute("""
                INSERT INTO quotes (username, client_id, tipo, filename, detalhes, custo_energia, preco_final, data_criacao, pdf_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (username, client_id, tipo, filename, detalhes, custo_energia, preco_final, data_atual, pdf_path))
            conn.commit()
        cls.log_activity(username, f"ORCAMENTO_GERADO_{tipo}")
        return True

    @staticmethod
    @st.cache_data(ttl="5m", max_entries=100, show_spinner=False)
    def get_client_profiles(username):
        with sqlite3.connect(DatabaseManager.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, nome_cliente, contato FROM client_profiles WHERE username = ? ORDER BY nome_cliente COLLATE NOCASE",
                (username,),
            )
            return cursor.fetchall()

    @classmethod
    def create_client_profile(cls, username, nome_cliente, contato):
        name = nome_cliente.strip()
        if not name:
            raise ValueError("Informe o nome do cliente.")

        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id FROM client_profiles WHERE username = ? AND nome_cliente = ? COLLATE NOCASE",
                (username, name),
            )
            existing_client = cursor.fetchone()
            if existing_client:
                return existing_client[0], False

            cursor.execute(
                """
                INSERT INTO client_profiles (username, nome_cliente, contato, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (username, name, contato.strip(), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            client_id = cursor.lastrowid
            conn.commit()

        cls.get_client_profiles.clear()
        cls.log_activity(username, f"CLIENTE_CADASTRADO_{name}")
        return client_id, True

    @classmethod
    def get_client_profile(cls, username, client_id):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, nome_cliente FROM client_profiles WHERE id = ? AND username = ?",
                (client_id, username),
            )
            return cursor.fetchone()

    @classmethod
    def save_client_record(cls, username, nome_cliente, contato, servico_feito, valor_cobrado, status):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO clients (username, nome_cliente, contato, servico_feito, valor_cobrado, status, data_registro)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (username, nome_cliente, contato, servico_feito, valor_cobrado, status, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                cursor.execute("""
                    INSERT OR IGNORE INTO client_profiles (username, nome_cliente, contato, created_at)
                    VALUES (?, ?, ?, ?)
                """, (username, nome_cliente.strip(), contato.strip(), datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            cls.get_client_profiles.clear()
            cls.log_activity(username, f"CLIENTE_REGISTRADO_{nome_cliente}")
            return True, "Registro do cliente salvo com sucesso!"
        except Exception as exc:
            return False, f"Erro ao salvar registro do cliente: {exc}"

    @classmethod
    def get_user_clients(cls, username):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, nome_cliente, contato, servico_feito, valor_cobrado, status, data_registro FROM clients WHERE username = ? ORDER BY id DESC", (username,))
            return cursor.fetchall()

    @classmethod
    def delete_client_record(cls, record_id):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM clients WHERE id = ?", (record_id,))
                conn.commit()
            return True
        except Exception:
            return False

    @classmethod
    def save_material_record(cls, username, nome_material, custo_unitario, unidade_medida):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO materials (username, nome_material, custo_unitario, unidade_medida, data_registro)
                    VALUES (?, ?, ?, ?, ?)
                """, (username, nome_material, custo_unitario, unidade_medida, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            cls.log_activity(username, f"MATERIAL_REGISTRADO_{nome_material}")
            return True, "Material cadastrado com sucesso!"
        except Exception as exc:
            return False, f"Erro ao salvar material: {exc}"

    @classmethod
    def get_user_materials(cls, username):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, nome_material, custo_unitario, unidade_medida, data_registro FROM materials WHERE username = ? ORDER BY id DESC", (username,))
            return cursor.fetchall()

    @classmethod
    def delete_material_record(cls, record_id):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM materials WHERE id = ?", (record_id,))
                conn.commit()
            return True
        except Exception:
            return False

    @classmethod
    def save_machine_record(cls, username, nome_maquina, tipo_maquina, custo_hora, potencia_ou_area):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO machines (username, nome_maquina, tipo_maquina, custo_hora, potencia_ou_area, data_registro)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (username, nome_maquina, tipo_maquina, custo_hora, potencia_ou_area, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            cls.log_activity(username, f"MAQUINA_REGISTRADA_{nome_maquina}")
            return True, "Máquina cadastrada com sucesso!"
        except Exception as exc:
            return False, f"Erro ao salvar máquina: {exc}"

    @classmethod
    def get_user_machines(cls, username):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, nome_maquina, tipo_maquina, custo_hora, potencia_ou_area, data_registro FROM machines WHERE username = ? ORDER BY id DESC", (username,))
            return cursor.fetchall()

    @classmethod
    def delete_machine_record(cls, record_id):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM machines WHERE id = ?", (record_id,))
                conn.commit()
            return True
        except Exception:
            return False

    @classmethod
    def get_user_quotes(cls, username):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT quotes.tipo, quotes.filename, quotes.detalhes, quotes.custo_energia,
                       quotes.preco_final, quotes.data_criacao, quotes.pdf_path,
                       COALESCE(client_profiles.nome_cliente, 'Não informado')
                FROM quotes
                LEFT JOIN client_profiles ON client_profiles.id = quotes.client_id
                WHERE quotes.username = ?
                ORDER BY quotes.id DESC
            """, (username,))
            return cursor.fetchall()

    @classmethod
    def get_dashboard_stats(cls, username):
        stats = {
            "total_faturamento": 0.0,
            "total_orcamentos": 0,
            "ticket_medio": 0.0,
            "faturamento_por_mes": {},
            "faturamento_por_servico": {"3D": 0.0, "2D": 0.0},
            "recentes": [],
            "variacoes": {"faturamento": 0.0, "orcamentos": 0.0, "ticket": 0.0},
        }
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT SUM(preco_final), COUNT(id) FROM quotes WHERE username = ?", (username,))
                row = cursor.fetchone()
                if row and row[1] > 0:
                    stats["total_faturamento"] = row[0] or 0.0
                    stats["total_orcamentos"] = row[1]
                    stats["ticket_medio"] = stats["total_faturamento"] / stats["total_orcamentos"]

                current_month = datetime.now().strftime("%Y-%m")
                previous_month = (datetime.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
                cursor.execute("SELECT COALESCE(SUM(preco_final), 0), COUNT(id) FROM quotes WHERE username = ? AND strftime('%Y-%m', data_criacao) = ?", (username, current_month))
                current_revenue, current_quotes = cursor.fetchone()
                cursor.execute("SELECT COALESCE(SUM(preco_final), 0), COUNT(id) FROM quotes WHERE username = ? AND strftime('%Y-%m', data_criacao) = ?", (username, previous_month))
                previous_revenue, previous_quotes = cursor.fetchone()

                def percentage_change(current, previous):
                    if previous == 0:
                        return 100.0 if current > 0 else 0.0
                    return ((current - previous) / previous) * 100.0

                current_ticket = current_revenue / current_quotes if current_quotes else 0.0
                previous_ticket = previous_revenue / previous_quotes if previous_quotes else 0.0
                stats["variacoes"] = {
                    "faturamento": percentage_change(current_revenue, previous_revenue),
                    "orcamentos": percentage_change(current_quotes, previous_quotes),
                    "ticket": percentage_change(current_ticket, previous_ticket),
                }

                cursor.execute("SELECT tipo, SUM(preco_final) FROM quotes WHERE username = ? GROUP BY tipo", (username,))
                for tipo, val in cursor.fetchall():
                    if "3D" in tipo.upper():
                        stats["faturamento_por_servico"]["3D"] += val
                    else:
                        stats["faturamento_por_servico"]["2D"] += val

                cursor.execute("SELECT strftime('%m', data_criacao) as mes, SUM(preco_final) FROM quotes WHERE username = ? GROUP BY mes ORDER BY mes", (username,))
                for mes, val in cursor.fetchall():
                    stats["faturamento_por_mes"][mes] = val

                cursor.execute("SELECT filename, tipo, preco_final, data_criacao FROM quotes WHERE username = ? ORDER BY id DESC LIMIT 5", (username,))
                stats["recentes"] = cursor.fetchall()
        except Exception:
            pass
        return stats

    @classmethod
    def get_all_users(cls):
        with sqlite3.connect(cls.DB_NAME) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, username, created_at, is_admin FROM users ORDER BY id ASC")
            return cursor.fetchall()

    @classmethod
    def admin_toggle_user_admin(cls, user_id, make_admin):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("UPDATE users SET is_admin = ? WHERE id = ?", (1 if make_admin else 0, user_id))
                conn.commit()
            return True
        except Exception:
            return False

    @classmethod
    def admin_create_user(cls, username, password, is_admin=False):
        username = username.strip()
        if not username or not password:
            return False, "Usuário e senha são obrigatórios."
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                data_criacao = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn.execute("INSERT INTO users (username, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?)", (username, cls.hash_password(password), data_criacao, 1 if is_admin else 0))
                conn.execute("INSERT INTO user_settings (username, moeda, taxa_imposto, margem_padrao, notificacoes, tema, updated_at) VALUES (?, 'R$', 0.0, 100.0, 1, 'Light', ?)", (username, data_criacao))
                conn.commit()
            cls.log_activity(username, "CONTA_CRIADA_PELO_ADMIN")
            return True, "Usuário criado com sucesso."
        except sqlite3.IntegrityError:
            return False, "Nome de usuário já existe."
        except Exception as exc:
            return False, f"Erro ao criar usuário: {exc}"

    @classmethod
    def admin_delete_user(cls, user_id):
        try:
            with sqlite3.connect(cls.DB_NAME) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT username FROM users WHERE id = ?", (user_id,))
                row = cursor.fetchone()
                if not row:
                    return False
                username = row[0]
                cursor.execute("DELETE FROM quotes WHERE username = ?", (username,))
                cursor.execute("DELETE FROM clients WHERE username = ?", (username,))
                cursor.execute("DELETE FROM materials WHERE username = ?", (username,))
                cursor.execute("DELETE FROM machines WHERE username = ?", (username,))
                cursor.execute("DELETE FROM user_settings WHERE username = ?", (username,))
                cursor.execute("DELETE FROM user_activity_logs WHERE username = ?", (username,))
                cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
                conn.commit()
            cls.log_activity(username, "CONTA_EXCLUIDA_PELO_ADMIN")
            return True
        except Exception:
            return False


class GeometryAnalyzer:
    @staticmethod
    def analyze_stl(file_path: str) -> dict:
        mesh = trimesh.load(file_path)
        if isinstance(mesh, trimesh.Scene):
            if len(mesh.geometry) > 0:
                mesh = list(mesh.geometry.values())[0]
            else:
                raise ValueError("Arquivo STL vazio ou cena inválida.")

        volume = float(mesh.volume)
        area = float(mesh.area)
        bounds = mesh.bounds
        extents = mesh.extents

        return {
            "mesh": mesh,
            "volume_cm3": volume / 1000.0,
            "area_cm2": area / 100.0,
            "dim_x": float(extents[0]),
            "dim_y": float(extents[1]),
            "dim_z": float(extents[2]),
            "min_z": float(bounds[0][2]),
            "max_z": float(bounds[1][2]),
        }

    @staticmethod
    def analyze_dxf(file_path: str) -> dict:
        doc = ezdxf.readfile(file_path)
        msp = doc.modelspace()

        total_length = 0.0
        entity_counts = {"LINE": 0, "CIRCLE": 0, "ARC": 0, "LWPOLYLINE": 0, "SPLINE": 0}
        primitives = []

        for e in msp:
            et = e.dxftype()
            if et in entity_counts:
                entity_counts[et] += 1
            try:
                if et == "LINE":
                    p1 = tuple(e.dxf.start)
                    p2 = tuple(e.dxf.end)
                    total_length += math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                    primitives.append({"type": "LINE", "p1": p1, "p2": p2})
                elif et == "CIRCLE":
                    center = tuple(e.dxf.center)
                    r = float(e.dxf.radius)
                    total_length += 2 * math.pi * r
                    primitives.append({"type": "CIRCLE", "center": center, "radius": r})
                elif et == "ARC":
                    center = tuple(e.dxf.center)
                    r = float(e.dxf.radius)
                    sa = float(e.dxf.start_angle)
                    ea = float(e.dxf.end_angle)
                    angle = math.radians((ea - sa) % 360)
                    total_length += r * angle
                    primitives.append({"type": "ARC", "center": center, "radius": r, "start_angle": sa, "end_angle": ea})
                elif et == "LWPOLYLINE":
                    pts = []
                    try:
                        for p in e.get_points():
                            pts.append((float(p[0]), float(p[1])))
                        for i in range(len(pts) - 1):
                            total_length += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
                        primitives.append({"type": "LWPOLYLINE", "points": pts})
                    except Exception:
                        pass
                elif et == "SPLINE":
                    try:
                        pts = [(float(v[0]), float(v[1])) for v in e.control_points]
                        primitives.append({"type": "SPLINE", "points": pts})
                    except Exception:
                        pass
            except Exception:
                pass

        return {
            "total_length_mm": total_length,
            "entity_counts": entity_counts,
            "primitives": primitives,
        }


def parse_percentage(value, field_name, default=None):
    raw = str(value).strip().replace(",", ".")
    if not raw and default is not None:
        return float(default)
    try:
        percentage = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} deve ser numérico.") from exc
    if not 0 <= percentage <= 100:
        raise ValueError(f"{field_name} deve estar entre 0% e 100%.")
    return percentage


def parse_money(value, field_name, default=None):
    raw = str(value).strip().replace(",", ".")
    if not raw and default is not None:
        return float(default)
    try:
        amount = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} deve ser numérico.") from exc
    if amount < 0:
        raise ValueError(f"{field_name} não pode ser negativo.")
    return amount


def format_currency(value):
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def initialize_app_state():
    if "current_user" not in st.session_state:
        st.session_state.current_user = None
    if "is_admin" not in st.session_state:
        st.session_state.is_admin = False
    if "quote_mode" not in st.session_state:
        st.session_state.quote_mode = "3D"
    if "uploaded_path" not in st.session_state:
        st.session_state.uploaded_path = None
    if "uploaded_file_id" not in st.session_state:
        st.session_state.uploaded_file_id = None
    if "last_upload_name" not in st.session_state:
        st.session_state.last_upload_name = None
    if "last_analysis" not in st.session_state:
        st.session_state.last_analysis = None
    if "current_nav" not in st.session_state:
        st.session_state.current_nav = "Home"
    if "quote_client_id" not in st.session_state:
        st.session_state.quote_client_id = None


def login_form():
    st.sidebar.markdown("### Acesso")
    st.sidebar.caption("Somente administradores podem criar novos usuários.")
    username = st.sidebar.text_input("Usuário")
    password = st.sidebar.text_input("Senha", type="password")
    if st.sidebar.button("Entrar"):
        success, response = DatabaseManager.login_user(username, password)
        if success:
            st.session_state.current_user = username
            st.session_state.is_admin = response["is_admin"]
            st.session_state.last_analysis = None
            st.session_state.quote_client_id = None
            st.session_state.uploaded_path = None
            st.session_state.uploaded_file_id = None
            st.session_state.last_upload_name = None
            st.session_state.current_nav = "Home"
            st.sidebar.success("Login realizado com sucesso!")
            st.rerun()
        else:
            st.sidebar.error(response)


def render_shortcut_buttons():
    st.markdown("### Atalhos do painel")
    shortcut_options = ["Home", "Dashboard", "Orçamento", "Histórico", "Clientes", "Materiais", "Máquinas", "Configurações"]
    cols = st.columns(4)
    for index, option in enumerate(shortcut_options):
        with cols[index % 4]:
            if st.button(option, key=f"shortcut_{index}_{option}", width="stretch"):
                st.session_state.current_nav = option
                if st.session_state.current_user:
                    st.rerun()
                else:
                    st.info("Faça login para acessar esta área.")


def get_active_filename():
    if st.session_state.get("last_upload_name"):
        return st.session_state.last_upload_name
    if st.session_state.get("uploaded_path"):
        return os.path.basename(st.session_state.uploaded_path)
    return "arquivo"


def render_landing_page():
    st.markdown("""
    <div class="page-shell">
      <header class="hero">
        <div class="hero-copy">
          <span class="eyebrow">Plataforma industrial · SolidMetrics</span>
          <h1>Da geometria do projeto ao orçamento profissional, em uma jornada simples e visual.</h1>
          <p>O SolidMetrics conecta análise de arquivos técnicos, preview interativo, cálculo de custo, emissão de PDF e gestão operacional em uma experiência que parece um site moderno de operação industrial.</p>
          <div class="cta-row">
            <a class="btn btn-primary btn-3d" href="#funcionalidades">Explorar o sistema</a>
            <a class="btn btn-secondary btn-3d" href="#fluxo">Ver o fluxo</a>
          </div>
          <ul class="pill-list">
            <li>Upload seguro</li>
            <li>Preview 3D/2D</li>
            <li>Orçamento automático</li>
            <li>PDF e histórico</li>
          </ul>
        </div>
        <div class="hero-visual">
          <div class="orbital-glow"></div>
          <div class="hero-card">
            <img class="brand-mark" src="assets/logo.svg" alt="Logo do SolidMetrics" />
            <div class="scene">
              <div class="stage">
                <div class="cube">
                  <div class="face face-front"><span>Dashboard</span><strong>Métricas</strong></div>
                  <div class="face face-right"><span>Orçamentos</span><strong>Fluxo</strong></div>
                  <div class="face face-left"><span>Materiais</span><strong>Cadastro</strong></div>
                  <div class="face face-top"><span>Análises</span><strong>3D</strong></div>
                  <div class="face face-bottom"><span>Relatórios</span><strong>PDF</strong></div>
                  <div class="face face-back"><span>Clientes</span><strong>Gestão</strong></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </header>
      <main>
        <section id="funcionalidades" class="section">
          <div class="section-heading">
            <span class="eyebrow">Funcionalidades</span>
            <h2>Uma plataforma pensada para operar com velocidade e clareza</h2>
          </div>
          <div class="card-grid">
            <article class="info-card"><h3>Leitura inteligente</h3><p>Recebe arquivos e transforma informações do desenho em dados prontos para análise, com foco em precisão e rastreabilidade.</p></article>
            <article class="info-card"><h3>Orçamento dinâmico</h3><p>Calcula custo, preço final e margem com base em materiais, máquinas e parâmetros específicos de cada serviço.</p></article>
            <article class="info-card"><h3>Gestão operacional</h3><p>Organiza clientes, materiais, máquinas e histórico de serviços em um painel visual para tomada de decisão e acompanhamento.</p></article>
            <article class="info-card"><h3>Relatórios e PDF</h3><p>Gera documentos com resumo, dados do orçamento e visualização vetorial para compartilhamento rápido com o cliente.</p></article>
          </div>
        </section>
        <section id="fluxo" class="section fluid-section">
          <div class="section-heading">
            <span class="eyebrow">Fluxo</span>
            <h2>Do upload ao fechamento do projeto em poucos passos</h2>
          </div>
          <div class="timeline">
            <article class="timeline-step"><div class="step-number">01</div><h3>Carregue o arquivo</h3><p>Suba um STL ou DXF e o sistema já prepara a análise da peça ou do desenho.</p></article>
            <article class="timeline-step"><div class="step-number">02</div><h3>Visualize e ajuste</h3><p>Use a preview interativa para conferir o resultado e decidir o melhor caminho de produção.</p></article>
            <article class="timeline-step"><div class="step-number">03</div><h3>Feche o orçamento</h3><p>Calcule o preço, gere o PDF e mantenha tudo organizado no histórico e na gestão do cliente.</p></article>
          </div>
        </section>
        <section class="section highlight-section">
          <div class="highlight-card">
            <div>
              <span class="eyebrow">Experiência</span>
              <h2>Uma interface que parece um painel real de operação, mas com a simplicidade de um site moderno.</h2>
              <p>Os atalhos, os cards e o fluxo foram organizados para que o usuário consiga entrar, entender e agir sem perder tempo.</p>
            </div>
            <div class="stats-list">
              <div class="stat-pill"><strong>1 fluxo</strong><span>de análise até o PDF pronto</span></div>
              <div class="stat-pill"><strong>3 módulos</strong><span>estruturados para orçamento, clientes e produção</span></div>
              <div class="stat-pill"><strong>0 fricção</strong><span>na navegação entre seções e ações</span></div>
            </div>
          </div>
        </section>
        <section id="demo" class="section demo-section">
          <div class="demo-shell">
            <div class="demo-window">
              <div class="demo-topbar">
                <div class="demo-topbar-title"><div class="dot"></div><span>SolidMetrics Studio</span></div>
                <div class="demo-status">Pronto para operar</div>
              </div>
              <div class="demo-body">
                <aside class="demo-sidebar">
                  <div class="demo-step active">Upload</div>
                  <div class="demo-step">Preview</div>
                  <div class="demo-step">Orçamento</div>
                  <div class="demo-step">PDF</div>
                </aside>
                <div class="demo-content">
                  <div class="demo-panel accent-panel">
                    <div class="panel-header"><h3>Visão do fluxo</h3><span>mais próximo de uma aplicação de operação</span></div>
                    <div class="demo-grid">
                      <ul class="metric-list">
                        <li><span>Arquivo</span><strong>STL / DXF</strong></li>
                        <li><span>Preview</span><strong>3D / 2D</strong></li>
                        <li><span>Valor</span><strong>orçamento automático</strong></li>
                      </ul>
                      <div class="mock-chart">
                        <div class="mock-bar" style="height: 48%"></div>
                        <div class="mock-bar" style="height: 70%"></div>
                        <div class="mock-bar" style="height: 56%"></div>
                        <div class="mock-bar" style="height: 88%"></div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
    """, unsafe_allow_html=True)
    render_shortcut_buttons()


def render_dashboard(username):
    stats = DatabaseManager.get_dashboard_stats(username)
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Faturamento total", format_currency(stats["total_faturamento"]))
    with col2:
        st.metric("Orçamentos", stats["total_orcamentos"])
    with col3:
        st.metric("Ticket médio", format_currency(stats["ticket_medio"]))
    with col4:
        st.metric("Conversão", f"{100.0 if stats['total_orcamentos'] else 0.0:.1f}%")

    if stats["recentes"]:
        st.subheader("Últimos projetos")
        recent_df = []
        for filename, tipo, preco_final, data_criacao in stats["recentes"]:
            recent_df.append({"arquivo": filename, "serviço": tipo, "valor": format_currency(preco_final), "data": data_criacao})
        st.dataframe(recent_df, width="stretch")
    else:
        st.info("Ainda não existem orçamentos salvos para este usuário.")


def save_uploaded_file(uploaded_file):
    if uploaded_file is None:
        return None
    suffix = Path(uploaded_file.name).suffix.lower()
    temp_dir = tempfile.gettempdir()
    temp_path = os.path.join(temp_dir, f"solidmetrics_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uploaded_file.name}")
    with open(temp_path, "wb") as handle:
        handle.write(uploaded_file.getbuffer())
    return temp_path


def render_quote_client_selector(username):
    profiles = DatabaseManager.get_client_profiles(username)

    with st.container(border=True):
        st.markdown("#### Cliente")
        st.caption("Selecione um cliente cadastrado ou adicione um novo antes de gerar o orçamento.")

        with st.expander("Adicionar novo cliente", icon=":material/person_add:"):
            with st.form("quote_client_form", border=False):
                new_client_name = st.text_input("Nome do cliente", key="quote_new_client_name")
                new_client_contact = st.text_input("Contato", key="quote_new_client_contact")
                save_client = st.form_submit_button("Adicionar cliente", icon=":material/person_add:")

            if save_client:
                try:
                    client_id, created = DatabaseManager.create_client_profile(
                        username,
                        new_client_name,
                        new_client_contact,
                    )
                    st.session_state.quote_client_id = client_id
                    if created:
                        st.toast("Cliente adicionado e selecionado.", icon=":material/check_circle:")
                    else:
                        st.toast("Esse cliente já estava cadastrado e foi selecionado.", icon=":material/person:")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        client_names = {profile[0]: profile[1] for profile in profiles}
        selected_client_id = st.selectbox(
            "Cliente do orçamento",
            [None, *client_names],
            format_func=lambda client_id: client_names.get(client_id, "Selecione um cliente"),
            key="quote_client_id",
        )
        if selected_client_id:
            st.caption(f"Cliente selecionado: {client_names[selected_client_id]}")
        elif not profiles:
            st.info("Cadastre o primeiro cliente para continuar.", icon=":material/person_add:")

    return selected_client_id


def render_quote_editor(username):
    st.subheader("Novo orçamento")
    selected_client_id = render_quote_client_selector(username)
    col_left, col_right = st.columns([1, 1])
    with col_left:
        st.radio("Tipo de serviço", ["3D", "2D"], horizontal=True, key="quote_mode")
        uploaded = st.file_uploader("Carregar arquivo", type=["stl", "dxf"], help="Use um arquivo STL para 3D ou DXF para corte laser")
        if uploaded is not None:
            upload_id = getattr(uploaded, "file_id", f"{uploaded.name}:{uploaded.size}")
            if st.session_state.uploaded_file_id != upload_id:
                st.session_state.uploaded_path = save_uploaded_file(uploaded)
                st.session_state.uploaded_file_id = upload_id
                st.session_state.last_upload_name = uploaded.name
                st.success(f"Arquivo carregado: {uploaded.name}")
        if st.session_state.uploaded_path:
            st.text(f"Arquivo ativo: {get_active_filename()}")

    with col_right:
        if st.session_state.quote_mode == "3D":
            settings = DatabaseManager.get_user_settings(username)
            with st.form("quote_3d"):
                preco_kg = st.text_input("Preço do filamento (R$/kg)", value="110")
                tempo_h = st.text_input("Tempo de impressão (h)", value="2")
                custo_maq_h = st.text_input("Custo hora máquina (R$/h)", value="35")
                lucro_pct = st.text_input("Margem de lucro (%)", value=str(settings.get("margem_padrao", 100)))
                perda_pct = st.text_input("Perda de material (%)", value="5")
                setup = st.text_input("Setup (R$)", value="0")
                embalagem = st.text_input("Embalagem (R$)", value="0")
                comissao_pct = st.text_input("Comissão (%)", value="0")
                submitted = st.form_submit_button("Calcular e salvar orçamento")
            if submitted:
                client = DatabaseManager.get_client_profile(username, selected_client_id) if selected_client_id else None
                if not client:
                    st.error("Selecione um cliente antes de calcular.")
                    return
                if not st.session_state.uploaded_path:
                    st.error("Carregue um arquivo antes de calcular.")
                    return
                try:
                    res = GeometryAnalyzer.analyze_stl(st.session_state.uploaded_path)
                    preco_kg_val = parse_money(preco_kg, "Preço do filamento")
                    tempo_h_val = parse_money(tempo_h, "Tempo")
                    custo_maq_h_val = parse_money(custo_maq_h, "Custo da máquina")
                    lucro_pct_val = parse_percentage(lucro_pct, "Margem de lucro")
                    perda_pct_val = parse_percentage(perda_pct, "Perda de material")
                    setup_val = parse_money(setup, "Setup")
                    embalagem_val = parse_money(embalagem, "Embalagem")
                    comissao_pct_val = parse_percentage(comissao_pct, "Comissão")

                    vol_cm3 = res.get("volume_cm3", 0)
                    peso_g = vol_cm3 * 1.25
                    custo_mat = peso_g * (preco_kg_val / 1000.0) * (1 + perda_pct_val / 100.0)
                    custo_maq = tempo_h_val * custo_maq_h_val
                    custo_base = custo_mat + custo_maq + setup_val + embalagem_val
                    subtotal = custo_base * (1 + lucro_pct_val / 100.0)
                    taxas_venda_pct = settings["taxa_imposto"] + comissao_pct_val
                    if taxas_venda_pct >= 100:
                        raise ValueError("Imposto + comissão devem totalizar menos de 100%.")
                    preco_final = subtotal / (1 - taxas_venda_pct / 100.0)

                    file_name = get_active_filename()
                    details = f"Cliente: {client[1]}\nVolume da peça: {vol_cm3:.2f}cm³ | Material Estimado: PLA | Custo Insumos: R${custo_base:.2f}"
                    pdf_path = BudgetPDFGenerator.generate_quote_pdf("Orçamento SolidMetrics", file_name, "Impressão 3D", details, custo_base, preco_final, source_path=st.session_state.uploaded_path, primitives=[])
                    DatabaseManager.save_quote(username, client[0], "Impressão 3D", file_name, details, custo_base, preco_final, pdf_path=pdf_path)
                    st.success(f"Orçamento salvo com sucesso! Preço final: {format_currency(preco_final)}")
                    with open(pdf_path, "rb") as pdf_file:
                        st.download_button("Baixar PDF", pdf_file.read(), file_name=os.path.basename(pdf_path))
                except Exception as exc:
                    st.error(f"Falha ao calcular: {exc}")
        else:
            settings = DatabaseManager.get_user_settings(username)
            with st.form("quote_2d"):
                chapa_custo = st.text_input("Custo da chapa (R$/m²)", value="45")
                velocidade = st.text_input("Velocidade de corte (mm/min)", value="25")
                custo_maquina_h = st.text_input("Custo hora máquina (R$/h)", value="35")
                lucro_pct = st.text_input("Margem de lucro (%)", value=str(settings.get("margem_padrao", 100)))
                perda_pct = st.text_input("Perda de material (%)", value="5")
                setup = st.text_input("Setup (R$)", value="0")
                embalagem = st.text_input("Embalagem (R$)", value="0")
                comissao_pct = st.text_input("Comissão (%)", value="0")
                submitted = st.form_submit_button("Calcular e salvar orçamento")
            if submitted:
                client = DatabaseManager.get_client_profile(username, selected_client_id) if selected_client_id else None
                if not client:
                    st.error("Selecione um cliente antes de calcular.")
                    return
                if not st.session_state.uploaded_path:
                    st.error("Carregue um arquivo antes de calcular.")
                    return
                try:
                    res = GeometryAnalyzer.analyze_dxf(st.session_state.uploaded_path)
                    chapa_custo_val = parse_money(chapa_custo, "Custo da chapa")
                    velocidade_val = parse_money(velocidade, "Velocidade de corte")
                    custo_maquina_h_val = parse_money(custo_maquina_h, "Custo da máquina")
                    lucro_pct_val = parse_percentage(lucro_pct, "Margem de lucro")
                    perda_pct_val = parse_percentage(perda_pct, "Perda de material")
                    setup_val = parse_money(setup, "Setup")
                    embalagem_val = parse_money(embalagem, "Embalagem")
                    comissao_pct_val = parse_percentage(comissao_pct, "Comissão")

                    length_mm = res.get("total_length_mm", 0.0)
                    area_m2 = max(length_mm / 1000.0, 1.0) * 0.01
                    custo_mat = chapa_custo_val * area_m2 * (1 + perda_pct_val / 100.0)
                    custo_maq = (length_mm / max(velocidade_val, 1.0) / 60.0) * custo_maquina_h_val
                    custo_base = custo_mat + custo_maq + setup_val + embalagem_val
                    subtotal = custo_base * (1 + lucro_pct_val / 100.0)
                    taxas_venda_pct = settings["taxa_imposto"] + comissao_pct_val
                    if taxas_venda_pct >= 100:
                        raise ValueError("Imposto + comissão devem totalizar menos de 100%.")
                    preco_final = subtotal / (1 - taxas_venda_pct / 100.0)

                    file_name = get_active_filename()
                    details = f"Cliente: {client[1]}\nPerímetro de corte: {length_mm:.2f}mm | Custo Insumos: R${custo_base:.2f}"
                    pdf_path = BudgetPDFGenerator.generate_quote_pdf("Orçamento SolidMetrics", file_name, "Corte a Laser", details, custo_base, preco_final, source_path=st.session_state.uploaded_path, primitives=res.get("primitives", []))
                    DatabaseManager.save_quote(username, client[0], "Corte a Laser", file_name, details, custo_base, preco_final, pdf_path=pdf_path)
                    st.success(f"Orçamento salvo com sucesso! Preço final: {format_currency(preco_final)}")
                    with open(pdf_path, "rb") as pdf_file:
                        st.download_button("Baixar PDF", pdf_file.read(), file_name=os.path.basename(pdf_path))
                except Exception as exc:
                    st.error(f"Falha ao calcular: {exc}")


def render_history(username):
    st.subheader("Histórico de orçamentos")
    rows = DatabaseManager.get_user_quotes(username)
    if not rows:
        st.info("Nenhum orçamento registrado ainda.")
        return
    data = []
    for tipo, filename, detalhes, custo, final, data_criacao, pdf_path, client_name in rows:
        data.append({"cliente": client_name, "serviço": tipo, "arquivo": filename, "detalhes": detalhes, "custo": format_currency(custo), "final": format_currency(final), "data": data_criacao, "pdf": pdf_path})
    st.dataframe(data, width="stretch")


def render_clients(username):
    st.subheader("Gestão de clientes")
    with st.form("client_form"):
        nome = st.text_input("Nome do cliente")
        contato = st.text_input("Contato")
        servico = st.text_area("Serviço realizado")
        valor = st.text_input("Valor cobrado (R$)", value="0")
        status = st.selectbox("Status", ["Pendente", "Em Produção", "Concluído", "Entregue"])
        submitted = st.form_submit_button("Salvar registro")
    if submitted:
        try:
            valor_f = float(valor.replace(",", "."))
            success, message = DatabaseManager.save_client_record(username, nome, contato, servico, valor_f, status)
            if success:
                st.success(message)
                st.rerun()
            else:
                st.error(message)
        except Exception as exc:
            st.error(f"Erro ao salvar cliente: {exc}")

    rows = DatabaseManager.get_user_clients(username)
    if rows:
        data = [{"id": row[0], "cliente": row[1], "contato": row[2], "serviço": row[3], "valor": format_currency(row[4]), "status": row[5], "data": row[6]} for row in rows]
        st.dataframe(data, width="stretch")
    else:
        st.info("Nenhuma atividade cadastrada.")


def render_materials(username):
    st.subheader("Materiais")
    with st.form("material_form"):
        nome = st.text_input("Nome do material")
        custo = st.text_input("Custo unitário (R$)", value="0")
        unidade = st.selectbox("Unidade", ["kg", "g", "m²", "cm²", "unidade", "metro linear"])
        submitted = st.form_submit_button("Salvar material")
    if submitted:
        try:
            custo_f = float(custo.replace(",", "."))
            success, message = DatabaseManager.save_material_record(username, nome, custo_f, unidade)
            if success:
                st.success(message)
                st.rerun()
            else:
                st.error(message)
        except Exception as exc:
            st.error(f"Erro ao salvar material: {exc}")

    rows = DatabaseManager.get_user_materials(username)
    if rows:
        data = [{"id": row[0], "material": row[1], "custo": format_currency(row[2]), "unidade": row[3], "data": row[4]} for row in rows]
        st.dataframe(data, width="stretch")
    else:
        st.info("Nenhum material cadastrado.")


def render_machines(username):
    st.subheader("Máquinas")
    with st.form("machine_form"):
        nome = st.text_input("Nome da máquina")
        tipo = st.selectbox("Tipo", ["Impressora 3D", "Corte a Laser", "Outros"])
        custo_hora = st.text_input("Custo hora (R$/h)", value="0")
        potencia_ou_area = st.text_input("Potência / Área")
        submitted = st.form_submit_button("Salvar máquina")
    if submitted:
        try:
            custo_hora_f = float(custo_hora.replace(",", "."))
            success, message = DatabaseManager.save_machine_record(username, nome, tipo, custo_hora_f, potencia_ou_area)
            if success:
                st.success(message)
                st.rerun()
            else:
                st.error(message)
        except Exception as exc:
            st.error(f"Erro ao salvar máquina: {exc}")

    rows = DatabaseManager.get_user_machines(username)
    if rows:
        data = [{"id": row[0], "máquina": row[1], "tipo": row[2], "custo/h": format_currency(row[3]), "potência/área": row[4], "data": row[5]} for row in rows]
        st.dataframe(data, width="stretch")
    else:
        st.info("Nenhuma máquina cadastrada.")


def render_settings(username):
    st.subheader("Configurações")
    settings = DatabaseManager.get_user_settings(username)
    with st.form("settings_form"):
        moeda = st.text_input("Moeda", value=settings.get("moeda", "R$"))
        taxa_imposto = st.text_input("Taxa de imposto (%)", value=str(settings.get("taxa_imposto", 0.0)))
        margem_padrao = st.text_input("Margem padrão (%)", value=str(settings.get("margem_padrao", 100.0)))
        notificacoes = st.checkbox("Ativar notificações", value=settings.get("notificacoes", True))
        tema = st.selectbox("Tema", ["Light", "Dark"], index=0 if settings.get("tema", "Light") == "Light" else 1)
        submitted = st.form_submit_button("Salvar configurações")
    if submitted:
        try:
            taxa_val = parse_percentage(taxa_imposto, "Taxa de imposto")
            margem_val = parse_percentage(margem_padrao, "Margem padrão")
            success, message = DatabaseManager.save_user_settings(username, moeda, taxa_val, margem_val, notificacoes, tema)
            if success:
                st.success(message)
                st.rerun()
            else:
                st.error(message)
        except Exception as exc:
            st.error(f"Erro ao salvar configurações: {exc}")


def render_admin_panel(username):
    st.subheader("Painel Admin")
    st.caption("Apenas administradores podem criar e gerenciar usuários.")
    with st.form("admin_create_user"):
        new_user = st.text_input("Usuário")
        new_password = st.text_input("Senha", type="password")
        is_admin = st.checkbox("Conceder acesso de administrador")
        submitted = st.form_submit_button("Criar usuário")
    if submitted:
        success, message = DatabaseManager.admin_create_user(new_user, new_password, is_admin)
        if success:
            st.success(message)
            st.rerun()
        else:
            st.error(message)

    users = DatabaseManager.get_all_users()
    if users:
        st.markdown("### Usuários cadastrados")
        st.dataframe([
            {
                "id": user_id,
                "usuário": username,
                "criado em": created_at,
                "admin": "Sim" if is_admin else "Não",
            }
            for user_id, username, created_at, is_admin in users
        ], width="stretch")
    else:
        st.info("Nenhum usuário cadastrado.")

    st.markdown("### Ações")
    for user_id, user_name, created_at, is_admin in users:
        cols = st.columns([3, 2, 2])
        with cols[0]:
            st.write(f"{user_name} • {'Admin' if is_admin else 'Usuário'}")
        with cols[1]:
            if st.button(f"Alternar admin · {user_name}", key=f"toggle_{user_id}"):
                DatabaseManager.admin_toggle_user_admin(user_id, not bool(is_admin))
                st.rerun()
        with cols[2]:
            if st.button(f"Excluir · {user_name}", key=f"delete_{user_id}"):
                if user_name != username:
                    DatabaseManager.admin_delete_user(user_id)
                    st.rerun()
                else:
                    st.warning("Você não pode excluir sua própria conta.")


def main():
    initialize_app_state()
    DatabaseManager.init_db()

    with st.sidebar:
        st.image(os.path.join(BASE_DIR, "assets", "logo.svg"), width=120)
        st.markdown("## SolidMetrics")
        st.caption("Análise, orçamento e gestão")
        if st.session_state.current_user:
            st.markdown(
                f"""
                <div class="sidebar-user-card">
                    <span>Área de trabalho</span>
                    <strong>{st.session_state.current_user}</strong>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.sidebar.button(
                "Sair",
                icon=":material/logout:",
                type="tertiary",
                width="stretch",
            ):
                st.session_state.current_user = None
                st.session_state.is_admin = False
                st.session_state.quote_client_id = None
                st.session_state.uploaded_path = None
                st.session_state.uploaded_file_id = None
                st.session_state.last_upload_name = None
                st.rerun()
        else:
            login_form()

        if st.session_state.current_user:
            st.markdown("<p class='sidebar-section-title'>Navegação</p>", unsafe_allow_html=True)
            nav_options = ["Home", "Dashboard", "Orçamento", "Histórico", "Clientes", "Materiais", "Máquinas", "Configurações"]
            if st.session_state.is_admin:
                nav_options.append("Painel Admin")
            nav = st.sidebar.radio(
                "Ir para",
                nav_options,
                horizontal=False,
                label_visibility="collapsed",
                width="stretch",
            )
            st.session_state.current_nav = nav
        else:
            st.session_state.current_nav = "Home"

    if not st.session_state.current_user:
        render_landing_page()
        return

    nav = st.session_state.current_nav
    st.markdown("<div class='page-shell'><div class='hero'><div class='hero-copy'><span class='eyebrow'>Studio operacional · SolidMetrics</span><h1>Bem-vindo ao painel de engenharia, orçamento e gestão.</h1><p>Use o fluxo completo para analisar arquivos, criar orçamentos e manter clientes, materiais e máquinas organizados.</p></div></div></div>", unsafe_allow_html=True)

    if nav == "Dashboard":
        render_dashboard(st.session_state.current_user)
    elif nav == "Orçamento":
        render_quote_editor(st.session_state.current_user)
    elif nav == "Histórico":
        render_history(st.session_state.current_user)
    elif nav == "Clientes":
        render_clients(st.session_state.current_user)
    elif nav == "Materiais":
        render_materials(st.session_state.current_user)
    elif nav == "Máquinas":
        render_machines(st.session_state.current_user)
    elif nav == "Configurações":
        render_settings(st.session_state.current_user)
    elif nav == "Painel Admin":
        render_admin_panel(st.session_state.current_user)
    else:
        st.subheader("Resumo do sistema")
        st.markdown("- Análise de arquivos STL e DXF")
        st.markdown("- Geração de PDF e armazenamento no histórico")
        st.markdown("- Gestão de clientes, materiais e máquinas")
        render_dashboard(st.session_state.current_user)


if __name__ == "__main__":
    main()
