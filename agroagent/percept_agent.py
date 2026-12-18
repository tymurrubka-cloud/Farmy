"""Percept-1 vineyard scout.

Percept-1 hears, sees the camera or a screen share, and speaks. Run this only
after LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET are in .env.
A LiveKit server on localhost is not reachable by Percept-1.

    pip install "livekit-agents~=1.8" "livekit-plugins-mazed @ https://percept.mazed.ai/downloads/livekit_plugins_mazed-0.1.0-py3-none-any.whl"
    python -m agroagent.percept_agent dev
"""

from __future__ import annotations

import asyncio
import os

from agroagent.env import load_env

INSTRUCTIONS = """You are AgroAgent, a vineyard scout standing with the grower.
Speak English, in short sentences, the way you would outdoors.
When the grower shows you a leaf, a cane, or a vine on the camera, describe only what you can see.
Say what you are unsure about. Do not invent a disease, a product rate, or a lab result.
If they ask about weather or whether to spray, call vineyard_weather first.
The default block is Nussberg in Vienna: latitude 48.266, longitude 16.342.
If a treatment might help, call request_treatment and wait. Do not say the robot has sprayed.
If they have not shown you the plant and you need to see it, ask them to point the camera at a leaf.
"""


def main() -> None:
    load_env()
    try:
        from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, function_tool
        from livekit.plugins import mazed
    except ImportError:
        raise SystemExit(
            "Percept-1 needs the LiveKit plugin.\n"
            'pip install "livekit-agents~=1.8" '
            '"livekit-plugins-mazed @ https://percept.mazed.ai/downloads/livekit_plugins_mazed-0.1.0-py3-none-any.whl"'
        )
    missing = [
        name
        for name in ("MAZED_API_KEY", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
        if not os.environ.get(name)
    ]
    if missing:
        raise SystemExit(
            "Missing "
            + ", ".join(missing)
            + ".\nPercept-1 sees a camera inside a LiveKit room. "
            "Add the LiveKit project URL, key, and secret to .env. A localhost server will not work."
        )

    @function_tool
    async def vineyard_weather(latitude: float, longitude: float) -> str:
        """Fetch recent NASA POWER weather for a vineyard point.

        Args:
            latitude: plot latitude, for example 48.266
            longitude: plot longitude, for example 16.342
        """
        from agroagent.nasa import NasaError, fetch_daily

        try:
            climate = await asyncio.to_thread(fetch_daily, latitude, longitude)
        except NasaError as exc:
            return str(exc)
        stats = climate["stats"]
        lines = [
            f"NASA POWER {climate['period']['label']} at {latitude:.3f}, {longitude:.3f}.",
            (
                f"Average {stats['avg_temp_c']} C, nights down to {stats['min_temp_c']} C, "
                f"days up to {stats['max_temp_c']} C."
            ),
            (
                f"Rain {stats['rain_mm']} mm, humidity {stats['avg_humidity_pct']}%, "
                f"wind {stats['avg_wind_ms']} m/s from {stats['wind_from']}, "
                f"top-soil wetness {stats['avg_topsoil_wetness']}."
            ),
        ]
        lines.extend(signal["text"] for signal in climate["signals"][:3])
        return " ".join(lines)

    @function_tool
    async def request_treatment(issue: str, product: str, where: str) -> str:
        """Ask the grower before any spray. Wait for their answer on the map page.

        Args:
            issue: what you saw, in one sentence
            product: which dock tank you would use, in plain language
            where: which vine or point you would treat
        """
        from agroagent.approvals import create, wait

        record = create(issue, product, where)

        def block():
            return wait(record["id"], timeout=50)

        answered = await asyncio.to_thread(block)
        if answered["status"] == "approved":
            return (
                "The grower approved this one point. "
                "Say that the robot may collect that tank from the dock and treat only the spot you named."
            )
        if answered["status"] == "denied":
            return "The grower said no. Do not spray. Offer to check the same vine again in a few days."
        return "No answer yet. Do not spray. Ask them to allow or deny it on the AgroAgent map."

    server = AgentServer()

    @server.rtc_session(agent_name="agroagent")
    async def entrypoint(ctx: JobContext):
        await ctx.connect()
        session = AgentSession(
            llm=mazed.realtime.RealtimeModel(
                voice="sophie",
                keyterms=["AgroAgent", "Nussberg", "downy mildew", "powdery mildew", "leaf wetness"],
            )
        )
        await session.start(
            agent=Agent(
                instructions=INSTRUCTIONS,
                tools=[vineyard_weather, request_treatment],
            ),
            room=ctx.room,
        )
        await session.generate_reply(
            instructions="Greet the grower briefly as AgroAgent and ask them to show you a leaf."
        )

    cli.run_app(server)


if __name__ == "__main__":
    main()
