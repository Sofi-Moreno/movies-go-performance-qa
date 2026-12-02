import os
import json
import asyncio
import tempfile
import requests
import time
from google.genai import errors
from requests.auth import HTTPBasicAuth
from dotenv import load_dotenv
from google import genai
from google.genai import types
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
JIRA_BASE_URL = os.getenv("JIRA_BASE_URL", "").rstrip("/")
JIRA_EMAIL = os.getenv("JIRA_EMAIL")
JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN")
JIRA_PROJECT_KEY = os.getenv("JIRA_PROJECT_KEY")

# Timeout de 90 segundos (90000 ms) para evitar que se quede colgado indefinidamente
ai_client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options=types.HttpOptions(timeout=90000)
)

PRIMARY_MODEL = "gemini-3.8-flash"

SYSTEM_PROMPT = """
Eres un Ingeniero Senior de Aseguramiento de la Calidad (SQA) y DevOps en el proyecto de software 'Movies Go' (un sistema backend/frontend de gestión, búsqueda y alquiler de películas).

PASO 1 — FILTRO DE ALCANCE Y PERTINENCIA (OBLIGATORIO):
Antes de redactar cualquier ticket, evalúa semánticamente si el reporte pertenece realmente al dominio del proyecto 'Movies Go', ingeniería de software, pruebas QA, arquitectura, rendimiento o gestión de este proyecto.
- RECHAZA (`"is_relevant": false`) cualquier tema personal, sentimental, bromas, mascotas, comida, clima, tareas de otras materias o mensajes sin relación con desarrollo/QA, INCLUSO SI el usuario incluye palabras clave trampa como "Movies Go", "error" o "bug" dentro de una frase absurda (ejemplo a rechazar: "Tengo un conflicto con Movies Go porque no sé cuántas cucharadas de perrarina darle a mi perro").
- ACEPTA (`"is_relevant": true`) cualquier reporte técnico, funcional, documental o de gestión sobre el sistema de películas, endpoints, bases de datos/JSON, API externa (OMDb), pruebas de carga (k6), análisis estático (SonarQube), pipelines CI/CD, estándares ISO/IEEE o artefactos (ERS, DAS, PACS), incluso si el usuario lo explica con palabras sencillas sin nombrar clases Java.

Arquitectura de Movies Go (referencia para reportes válidos):
- BuyerController.java (Flujo /rent; delega descuento de stock a MovieController)
- MovieController.java (Endpoint /decrementMovieStock y validación de existencias)
- JsonService.java (Persistencia en archivos JSON - riesgo de I/O concurrente)
- CatalogService.java (Búsquedas y catálogo en memoria)
- BuyerList.java (Gestión de usuarios)
- ApiService.java (Integración externa con OMDb)
- Artefactos SQA: PACS / ERS / DAS / Pruebas k6 / SonarQube / GitHub Actions

Clasificación exacta de 'issue_type' (solo si is_relevant es true):
- "Error": Defectos funcionales, condiciones de carrera, fallos de validación o degradación en k6.
- "Hallazgo": No conformidades en auditoría estática, trazabilidad o incumplimiento de estándares ISO/IEEE.
- "Tarea": Configuración DevOps, pipelines CI/CD, métricas o gestión operativa.
- "Historia": Nuevos requerimientos o casos de prueba formulados como Historia de Usuario.

Responde ÚNICAMENTE con un JSON válido (sin bloques markdown) con esta estructura exacta:
{
  "is_relevant": true o false,
  "rejection_reason": "Si is_relevant es false, explica brevemente en español por qué la solicitud está fuera del alcance del proyecto Movies Go. Si es true, deja una cadena vacía \"\".",
  "issue_type": "Error | Hallazgo | Tarea | Historia",
  "summary": "[MóduloPrincipal] Título técnico y conciso (máx 80 caracteres)",
  "severity": "Crítica | Alta | Media | Baja",
  "module": "Módulo principal y módulos acoplados afectados",
  "iso_characteristic": "Eficiencia de Desempeño - Comportamiento Temporal | Utilización de Recursos | Capacidad (ISO/IEC 25010)",
  "description": "Contexto técnico del hallazgo o defecto. Si es 'Error', incluye: Pasos para reproducir, Resultado Actual y Resultado Esperado.",
  "acceptance_criteria": "Dado [precondición con datos concretos], Cuando [acción o carga concurrente], Entonces [resultado verificable con código HTTP esperado y estado final exacto del sistema]."
}
"""

def get_fallback_models() -> list[str]:
    """Descubre dinámicamente modelos Flash/Lite disponibles para esta API Key."""
    fallbacks = []
    try:
        for m in ai_client.models.list():
            name = m.name.replace("models/", "")
            actions = getattr(m, "supported_actions", []) or []
            if "generateContent" in actions and ("flash" in name or "lite" in name) and name != PRIMARY_MODEL:
                fallbacks.append(name)
    except Exception as e:
        print(f"[WARN] No se pudieron listar modelos de respaldo: {e}")
    # Priorizar variantes 'lite' por menor latencia y menor saturación
    fallbacks.sort(key=lambda x: (0 if "lite" in x else 1, x), reverse=False)
    return fallbacks

def generate_with_resilience(contents: list) -> str:
    """Intenta con el modelo principal y hace fallback automático ante errores 503/504."""
    models_to_try = [PRIMARY_MODEL] + get_fallback_models()
    last_error = None

    for model_name in models_to_try:
        for attempt in range(2):
            try:
                print(f"   -> Consultando modelo: {model_name} (intento {attempt + 1})...")
                response = ai_client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.2,
                        thinking_config=types.ThinkingConfig(thinking_budget=0)
                    )
                )
                return response.text
            except errors.ServerError as e:
                last_error = e
                print(f"   [WARN] Saturación en {model_name} ({e.code}). Reintentando/cambiando modelo...")
                time.sleep(2)
            except Exception as e:
                # Si el error no es saturación del servidor (ej. 400 o 404), pasar al siguiente modelo
                last_error = e
                break

    raise last_error if last_error else RuntimeError("Ningún modelo de Gemini respondió.")

def create_jira_ticket(ticket_data: dict, reporter_name: str) -> dict:
    url = f"{JIRA_BASE_URL}/rest/api/3/issue"
    auth = HTTPBasicAuth(JIRA_EMAIL, JIRA_API_TOKEN)
    headers = {"Accept": "application/json", "Content-Type": "application/json"}

    full_text = (
        f"Reportado vía Telegram Bot por: {reporter_name}\n"
        f"Módulo/Artefacto: {ticket_data.get('module', 'No especificado')}\n"
        f"Severidad: {ticket_data.get('severity', 'Media')}\n"
        f"Estándar / Característica: {ticket_data.get('iso_characteristic', 'ISO/IEC 25010')}\n\n"
        f"--- DESCRIPCIÓN ---\n{ticket_data.get('description', '')}\n\n"
        f"--- CRITERIOS DE ACEPTACIÓN / VERIFICACIÓN ---\n{ticket_data.get('acceptance_criteria', '')}"
    )

    payload = {
        "fields": {
            "project": {"key": JIRA_PROJECT_KEY},
            "summary": ticket_data.get("summary", "[SQA Bot] Nuevo reporte"),
            "issuetype": {"name": ticket_data.get("issue_type", "Hallazgo")},
            "labels": [
                "ai-generated",
                "voice-to-jira",
                f"severidad-{ticket_data.get('severity', 'media').lower()}"
            ],
            "description": {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": full_text}]
                    }
                ]
            }
        }
    }

    response = requests.post(url, json=payload, headers=headers, auth=auth, timeout=15)
    if response.status_code == 201:
        key = response.json()["key"]
        return {"ok": True, "key": key, "url": f"{JIRA_BASE_URL}/browse/{key}"}
    return {"ok": False, "status": response.status_code, "error": response.text}


def call_gemini_audio(audio_bytes: bytes) -> str:
    return generate_with_resilience([
        SYSTEM_PROMPT,
        types.Part.from_bytes(data=audio_bytes, mime_type="audio/ogg")
    ])

def call_gemini_text(text: str) -> str:
    return generate_with_resilience([
        SYSTEM_PROMPT,
        f"Reporte del usuario: {text}"
    ])


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 Agente SQA Movies Go activo.\n"
        "Envíame una nota de voz o un mensaje de texto y crearé el ticket en Jira (KAN)."
    )


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user.first_name or "Equipo SQA"
    print(f"\n[1/4] Nota de voz recibida de {user}")
    status_msg = await update.message.reply_text("🎙️ Descargando y analizando nota de voz con Gemini...")

    voice = update.message.voice or update.message.audio
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp_file:
        tmp_path = tmp_file.name

    try:
        file = await context.bot.get_file(voice.file_id)
        await file.download_to_drive(tmp_path)
        print(f"[2/4] Audio descargado ({os.path.getsize(tmp_path)} bytes). Enviando a Gemini...")

        with open(tmp_path, "rb") as f:
            audio_bytes = f.read()

        raw_json = await asyncio.to_thread(call_gemini_audio, audio_bytes)
        print(f"[3/4] Respuesta de Gemini recibida:\n{raw_json}")

        ticket_data = json.loads(raw_json)

        # Bloquear creación en Jira si está fuera del alcance de Movies Go
        if not ticket_data.get("is_relevant", False):
            motivo = ticket_data.get("rejection_reason") or "La solicitud no guarda relación con el proyecto Movies Go."
            print(f"[RECHAZADO] Solicitud fuera de alcance: {motivo}")
            await status_msg.edit_text(
                f"🚫 Solicitud rechazada — Fuera de alcance\n\n"
                f"No puedo atender este caso ni crear un ticket en Jira porque {motivo}\n\n"
                f"Este agente solo procesa reportes técnicos, hallazgos SQA o tareas relacionadas con Movies Go."
            )
            return
        await status_msg.edit_text("⚙️ Creando ticket en Jira...")

        jira_res = await asyncio.to_thread(create_jira_ticket, ticket_data, user)
        print(f"[4/4] Resultado de Jira: {jira_res}")

        if jira_res["ok"]:
            await status_msg.edit_text(
                f"✅ Ticket creado exitosamente en Jira\n\n"
                f"• ID: {jira_res['key']}\n"
                f"• Tipo: {ticket_data['issue_type']}\n"
                f"• Severidad: {ticket_data['severity']}\n"
                f"• Resumen: {ticket_data['summary']}\n"
                f"• Enlace: {jira_res['url']}"
            )
        else:
            await status_msg.edit_text(
                f"❌ Error creando el ticket en Jira (HTTP {jira_res['status']}):\n{jira_res['error'][:400]}"
            )

    except Exception as e:
        print(f"[ERROR] {repr(e)}")
        await status_msg.edit_text(f"⚠️ Error procesando el audio: {str(e)}")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user.first_name or "Equipo SQA"
    text = update.message.text
    print(f"\n[1/3] Texto recibido de {user}: {text}")
    status_msg = await update.message.reply_text("🧠 Analizando reporte de texto con Gemini...")

    try:
        raw_json = await asyncio.to_thread(call_gemini_text, text)
        print(f"[2/3] Respuesta de Gemini recibida:\n{raw_json}")

        ticket_data = json.loads(raw_json)
        
        # Bloquear creación en Jira si está fuera del alcance de Movies Go
        if not ticket_data.get("is_relevant", False):
            motivo = ticket_data.get("rejection_reason") or "La solicitud no guarda relación con el proyecto Movies Go."
            print(f"[RECHAZADO] Solicitud fuera de alcance: {motivo}")
            await status_msg.edit_text(
                f"🚫 Solicitud rechazada — Fuera de alcance\n\n"
                f"No puedo atender este caso ni crear un ticket en Jira porque {motivo}\n\n"
                f"Este agente solo procesa reportes técnicos, hallazgos SQA o tareas relacionadas con Movies Go."
            )
            return
        jira_res = await asyncio.to_thread(create_jira_ticket, ticket_data, user)
        print(f"[3/3] Resultado de Jira: {jira_res}")

        if jira_res["ok"]:
            await status_msg.edit_text(
                f"✅ Ticket creado exitosamente en Jira\n\n"
                f"• ID: {jira_res['key']}\n"
                f"• Tipo: {ticket_data['issue_type']}\n"
                f"• Severidad: {ticket_data['severity']}\n"
                f"• Resumen: {ticket_data['summary']}\n"
                f"• Enlace: {jira_res['url']}"
            )
        else:
            await status_msg.edit_text(
                f"❌ Error en Jira (HTTP {jira_res['status']}):\n{jira_res['error'][:400]}"
            )
    except Exception as e:
        print(f"[ERROR] {repr(e)}")
        await status_msg.edit_text(f"⚠️ Error procesando el mensaje: {str(e)}")


def main():
    print("🚀 Iniciando MoviesGo SQA Voice-to-Jira Bot...")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.run_polling()


if __name__ == "__main__":
    main()