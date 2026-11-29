# 🤖 Agente SQA Voice-to-Jira — Movies Go

Asistente inteligente de Aseguramiento de la Calidad (SQA) y DevOps diseñado para el proyecto **Movies Go**. Transforma notas de voz y mensajes de texto enviados desde Telegram en tickets técnicos estructurados dentro de nuestro tablero de Jira (`KAN`), cumpliendo con los estándares **ISO/IEC 25010** e **ISO/IEC 29119**.

---

## 🧠 ¿Qué hace y cómo funciona por dentro?

El agente actúa como un puente automatizado entre nuestro equipo de QA en Telegram y el tablero de gestión en Jira:

1. **Captura (Telegram Bot API):** Recibe una nota de voz (`.ogg`) o un mensaje de texto desde el chat del bot.
2. **Análisis e Inteligencia (Google Gemini Multimodal):**
   * **Filtro de alcance:** Evalúa si el mensaje trata realmente sobre *Movies Go*, arquitectura, pruebas o documentación QA. Si detecta temas personales, bromas o mensajes fuera de contexto, rechaza la solicitud sin ensuciar el tablero.
   * **Clasificación técnica:** Si el reporte es válido, identifica el módulo afectado (`BuyerController`, `MovieController`, `JsonService`, `CatalogService`, `ApiService`, `k6`, etc.), asigna el tipo de incidencia (`Error`, `Hallazgo`, `Tarea` o `Historia`), determina la severidad y redacta los criterios de aceptación en formato *Dado-Cuando-Entonces*.
3. **Publicación (Jira REST API v3):** Toma el JSON generado por Gemini y crea automáticamente el ticket en el proyecto `KAN` con las etiquetas `ai-generated` y `voice-to-jira`.

---

## 📱 Cómo encontrar el bot en Telegram

1. Abre Telegram (en tu teléfono o computadora).
2. En la barra de búsqueda global, escribe exactamente:
   ```text
   @moviesgo_sqa_bot
   ```
3. Selecciona el bot **MoviesGo SQA Bot** y presiona **Iniciar** (o envía `/start`).
4. Envía una **nota de voz** o un **mensaje de texto** describiendo el hallazgo, bug o tarea. *(Recuerda: el bot solo responderá si algún miembro del equipo tiene el programa encendido en ese momento).*

---

## ⚙️ Instalación y Configuración (Primera vez)

Sigue estos pasos la primera vez que configures el bot en tu computadora:

### 1. Clonar el repositorio y entrar a la carpeta del agente

### 2. Configurar las credenciales (`.env`)
En esta carpeta encontrarás el archivo plantilla `.env.example` (o `env.example`). **No borres el archivo original** para mantener la plantilla intacta en el repositorio: simplemente **duplícalo y cámbiale el nombre a `.env`** (con el punto adelante).

### Abre tu nuevo archivo `.env` y pega las credenciales del equipo:
```env
TELEGRAM_BOT_TOKEN=tu_token_de_telegram
GEMINI_API_KEY=tu_api_key_de_gemini
JIRA_BASE_URL=[https://sqa-movies-go-team-m4.atlassian.net](https://sqa-movies-go-team-m4.atlassian.net)
JIRA_EMAIL=tu_correo_atlassian@est.ucab.edu.ve
JIRA_API_TOKEN=tu_token_de_atlassian
JIRA_PROJECT_KEY=KAN
```
*(El archivo `.gitignore` del repositorio ya ignora `.env` automáticamente para que las claves nunca se suban a GitHub).*

### 3. Instalar las dependencias de Python
Asegúrate de tener **Python 3.10 o superior** instalado y ejecuta los paquetes necesarios en la terminal:

* **Instalación recomendada (usando `requirements.txt`):**
  ```bash
  pip install -r requirements.txt
  ```
---

## 🚀 Cómo encender y apagar el bot

> ⚠️ **REGLA CRÍTICA DE OPERACIÓN — SOLO UNA INSTANCIA ENCENDIDA:**
> Telegram permite únicamente **una conexión activa** por bot. **No puede haber dos personas ejecutando el programa al mismo tiempo**, ya que Telegram arrojará un error de conflicto (`Conflict: terminated by other getUpdates request`) y detendrá el servicio.
> **Protocolo del equipo:** Avisa por el grupo antes de encender el bot en tu computadora y vuelve a avisar cuando lo apagues.

### Encender el bot
Ubicado dentro de la carpeta `agents/voice-to-jira`, ejecuta:
```bash
python voice_to_jira.py
```
Sabrás que está listo cuando veas en consola:
```text
🚀 Iniciando MoviesGo SQA Voice-to-Jira Bot...
```

### Apagar el bot
Cuando termines de usarlo, haz clic en la terminal y presiona **`Ctrl + C`** para detener el programa y liberar el bot para el resto del equipo.

---

## 🖥️ Monitoreo en Terminal y Tiempos de Respuesta

Mientras el bot esté encendido, la terminal mostrará paso a paso lo que ocurre con cada reporte recibido:

* **Cuando envías una nota de voz:**
  * `[1/4]` Nota de voz recibida en Telegram.
  * `[2/4]` Audio `.ogg` descargado temporalmente y enviado a Gemini.
  * `[3/4]` Respuesta JSON recibida y validada (o `[RECHAZADO]` si el mensaje está fuera de alcance).
  * `[4/4]` Ticket creado en Jira y enlace enviado de vuelta a Telegram.
* **Cuando envías un mensaje de texto:** Ejecuta los mismos pasos en tres etapas (`[1/3]` a `[3/3]`), saltándose la descarga de audio.

### ⏱️ ¿Por qué a veces tarda unos segundos extra en responder?
1. **Evaluación y cambio automático de modelos de IA:** El bot intenta procesar tu solicitud primero con el modelo principal (`gemini-3.8-flash`). Si los servidores de Google presentan alta demanda momentánea (errores `503` o `504`), el script detecta la saturación y evalúa automáticamente otros modelos alternativos disponibles (`flash` / `lite`) en la cuenta hasta completar el ticket sin que falle.
2. **Audio vs. Texto:** Las notas de voz requieren descargar el archivo desde Telegram y procesarlo de forma multimodal antes de generar el ticket, por lo que suelen tardar algunos **minutos**, mientras que los mensajes de texto suelen resolverse **un poco más rápido**.
