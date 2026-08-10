# CDTM JobBot

Servicio diario que lee los mensajes `[CDTM Jobs]` por IMAP sin modificarlos, consulta los PDFs y enlaces incluidos, separa y evalúa sus ofertas con OpenAI, y envía una notificación enriquecida por cada oferta relevante. SQLite conserva tanto los mensajes terminados como las notificaciones ya enviadas.

## Requisitos

- Docker Engine y Docker Compose v2.
- Acceso IMAP/SMTP habilitado en la cuenta.
- Una clave de API de OpenAI con facturación habilitada.

## 1. Averiguar los servidores de correo

Pregunta al administrador de CDTM qué proveedor gestiona `cdtm.com` o revisa la configuración de la cuenta en el cliente de correo. Valores habituales:

| Proveedor | IMAP | SMTP | Notas |
|---|---|---|---|
| Google Workspace | `imap.gmail.com:993` | `smtp.gmail.com:587` | Activa IMAP si la administración lo requiere y usa una contraseña de aplicación cuando haya verificación en dos pasos. |
| Microsoft 365 | `outlook.office365.com:993` | `smtp.office365.com:587` | La organización debe permitir IMAP y SMTP autenticado para la cuenta. |
| Otro proveedor | Consulta su documentación | Consulta su documentación | IMAP debe usar SSL; SMTP está configurado para STARTTLS. |

Una contraseña normal puede no funcionar si existe MFA, OAuth obligatorio o una política corporativa que deshabilita autenticación básica. En ese caso, solicita una contraseña de aplicación o autorización al administrador. Esta versión usa usuario/contraseña, no OAuth.

## 2. Configuración

```bash
cp .env.example .env
```

Edita `.env`. Son obligatorios `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`, `OPENAI_API_KEY` y `SMTP_HOST`. Si `SMTP_USER` o `SMTP_PASSWORD` quedan vacíos, se reutilizan los valores IMAP. `.env` está ignorado por Git.

Crea la clave en el [panel de API de OpenAI](https://platform.openai.com/api-keys) y guárdala únicamente en `.env`. El modelo predeterminado es `gpt-5.6-luna`, adecuado para clasificación sensible al coste; puedes sustituirlo mediante `OPENAI_MODEL` por cualquier modelo de texto disponible en tu proyecto.

`SMTP_USE_TLS=true` significa STARTTLS, normalmente en el puerto 587. El contenedor fija por defecto `PROFILE_PATH=/app/profile.md` y `STATE_DB_PATH=/data/state.db`.

Edita `profile.md` con experiencia, habilidades, sectores, ubicaciones, idiomas, restricciones y tipos de puesto buscados. Se monta en modo lectura y puede cambiarse sin reconstruir la imagen; el siguiente ciclo cargará su contenido actualizado.

La confianza mínima acepta `baja`, `media` o `alta`. Con el valor predeterminado `media`, una oferta marcada relevante con confianza baja no genera una notificación.

## 3. Construir y arrancar

```bash
docker compose up -d --build
docker compose logs -f
```

El servicio se reinicia automáticamente salvo que se detenga expresamente. Ejecuta el ciclo diariamente a `RUN_HOUR:00` en `Europe/Madrid`; la zona horaria se puede cambiar con `TIMEZONE`.

## 4. Prueba manual

```bash
docker compose run --rm bot --run-once
```

El comando usa el mismo volumen `data`, por lo que respeta la deduplicación real. Para observar una prueba sin esperar al scheduler también se pueden consultar sus logs al terminar.

## Comportamiento ante errores

- IMAP, OpenAI y SMTP se reintentan tres veces con backoff exponencial.
- Un correo defectuoso no detiene el procesamiento de los demás y queda pendiente para el ciclo siguiente.
- Un mensaje solo se marca terminado cuando todas sus notificaciones relevantes han salido. Cada notificación también se registra, evitando duplicados tras un fallo parcial.
- Si tres ciclos completos consecutivos fallan, se intenta enviar una única alerta. Una ejecución satisfactoria reinicia el contador y habilita una futura alerta.
- El bot abre `INBOX` en modo de solo lectura y usa `BODY.PEEK[]`: no marca, mueve ni borra mensajes.
- Los PDFs adjuntos y hasta 15 enlaces HTTP(S) públicos por correo se convierten a texto para enriquecer el análisis. Se aplican límites de tamaño, tiempo y red; los enlaces inaccesibles se registran y se omiten sin detener el correo. Los PDFs escaneados sin capa de texto no incluyen OCR y pueden no aportar contenido.
- La notificación separa empresa, ubicación, modalidad y remuneración. Cuando el sueldo no está publicado, el modelo puede dar un rango orientativo marcado explícitamente como `estimada`; no debe interpretarse como una cifra ofrecida por la empresa.

## Estado y copias de seguridad

El estado está en `/data/state.db`, dentro del volumen Docker nombrado `jobbot-state`. `docker compose down` conserva el volumen; no uses `docker compose down -v` salvo que quieras borrar deliberadamente todo el historial.

Para hacer una copia coherente, detén primero el servicio y copia la base de datos:

```bash
docker compose stop bot
docker compose cp bot:/data/state.db ./state.db.backup
```

Para copias de seguridad en el host resulta más práctico usar una herramienta de backup de volúmenes Docker. Nunca copies la base mientras el bot esté escribiendo en ella.
