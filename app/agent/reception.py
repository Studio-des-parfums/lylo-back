"""Session « réception » : conversation d'accueil légère sur le robot (voir prompts/reception.py).

Pas d'avatar, pas de quiz, un seul outil (end_conversation). Coupure automatique au silence
et au bout de MAX_DURATION_S pour borner le coût (Deepgram / OpenAI / Cartesia).
"""
import asyncio
import json
import logging

import httpx
from livekit.agents import Agent, AgentSession, JobContext, function_tool
from livekit.plugins import cartesia, deepgram, openai

from app.agent.prompts.reception import reception_prompt
from app.config import get_settings
from app.llm import OPENROUTER_BASE_URL

logger = logging.getLogger("lylo.agent.reception")

MAX_DURATION_S = 180.0
# Le SDK passe l'utilisateur en "away" après 15 s de silence ; on coupe peu après.
AWAY_GRACE_S = 5.0


async def run_reception(ctx: JobContext, config: dict, http: httpx.AsyncClient) -> None:
    settings = get_settings()
    lang = config.get("language", "fr")
    ai_name = "Rose" if config.get("voice_gender", "female") == "female" else "Florian"
    brand = (config.get("brand") or "lylo").capitalize()
    room = ctx.room.name
    closing = [False]

    def shutdown(reason: str):
        if closing[0]:
            return
        closing[0] = True
        logger.info(f"[RECEPTION] Fermeture ({reason}) room={room}")
        ctx.shutdown(reason=reason)

    @function_tool
    async def end_conversation():
        """Ends the welcome conversation. Call IMMEDIATELY after your farewell sentence. / Termine la conversation d'accueil."""
        # Laisse le temps à la phrase d'au revoir d'être jouée.
        asyncio.get_running_loop().call_later(3.0, shutdown, "end_conversation")
        return "ok"

    agent = Agent(instructions=reception_prompt(lang, ai_name, brand), tools=[end_conversation])
    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language=lang),
        llm=openai.LLM(
            model="openai/gpt-4.1-mini",
            base_url=OPENROUTER_BASE_URL,
            api_key=settings.openrouter_api_key,
        ),
        tts=cartesia.TTS(
            api_key=settings.cartesia_api_key,
            model="sonic-3",
            voice=config["voice_id"],
            language=lang,
        ),
        vad=ctx.proc.userdata["vad"],
        turn_handling={
            "endpointing": {"mode": "dynamic", "min_delay": 0.5, "max_delay": 3.0},
            "interruption": {"enabled": False},
        },
    )

    try:
        await session.start(room=ctx.room, agent=agent)
    except Exception as e:
        logger.exception(f"[RECEPTION] ❌ session.start(): {e}")
        await http.aclose()
        return
    logger.info(f"[RECEPTION] ✅ Session démarrée room={room} lang={lang}")

    away_task: list[asyncio.Task | None] = [None]

    async def _away_then_close():
        try:
            await asyncio.sleep(AWAY_GRACE_S)
            shutdown("silence")
        except asyncio.CancelledError:
            pass

    @session.on("user_state_changed")
    def _on_user_state(ev):
        if ev.new_state == "away":
            away_task[0] = asyncio.ensure_future(_away_then_close())
        elif away_task[0] and not away_task[0].done():
            away_task[0].cancel()

    @session.on("agent_state_changed")
    def _on_agent_state(ev):
        if ev.new_state == "speaking" and away_task[0] and not away_task[0].done():
            away_task[0].cancel()
        asyncio.ensure_future(_publish_state({"type": "agent_state", "state": ev.new_state}))

    async def _publish_state(payload: dict):
        try:
            await ctx.room.local_participant.publish_data(
                json.dumps(payload).encode("utf-8"), topic="state", reliable=True
            )
        except Exception:
            pass

    first_handled = [False]

    def _on_data(packet):
        try:
            msg = json.loads(packet.data.decode("utf-8"))
        except Exception:
            return
        if msg.get("type") == "reception_first_utterance" and not first_handled[0]:
            first_handled[0] = True
            text = (msg.get("text") or "").strip()
            if text:
                logger.info(f"[RECEPTION] Premier énoncé (local) : {text!r}")
                asyncio.ensure_future(session.generate_reply(user_input=text))
        elif msg.get("type") == "reception_stop":
            shutdown("client_stop")

    ctx.room.on("data_received", _on_data)
    ctx.room.on("participant_disconnected", lambda p: shutdown("client_left"))

    # Plafond dur de durée.
    asyncio.get_running_loop().call_later(MAX_DURATION_S, shutdown, "max_duration")

    async def _on_shutdown():
        await http.aclose()
        logger.info(f"[RECEPTION] Terminée room={room}")

    ctx.add_shutdown_callback(_on_shutdown)
