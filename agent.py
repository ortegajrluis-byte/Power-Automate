"""
agent.py — voice-based career assistant.

Talk to it naturally. It listens through your microphone, transcribes locally
with OpenAI Whisper, sends what you said to Claude, and speaks the reply back
with Windows text-to-speech (pyttsx3). It can:

  - log new projects, skills, accomplishments, and certification progress
  - summarize your portfolio
  - generate resume bullets
  - draft a year-end review
  - tailor your experience to a job description you paste in

Everything is stored in career_log.json (see career_log.py).

Usage:
    setx ANTHROPIC_API_KEY "sk-ant-..."     # then open a new terminal
    python agent.py                          # voice mode (needs mic + speakers)
    python agent.py --text                   # type instead of speak (great for testing)
    python agent.py --whisper-model small    # base (default) | small | medium ...

Say "goodbye", "quit", or "exit" (or press Ctrl+C) to stop.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import anthropic

import career_log as cl

MODEL = "claude-opus-4-8"
WAKE_DOWN_PHRASES = {"goodbye", "good bye", "quit", "exit", "stop listening", "bye"}

# ----------------------------------------------------------------------------
# Tools Claude can call to mutate the log. Generation tasks (summaries, resume
# bullets, reviews, tailoring) need no tool — Claude reads the log from the
# system prompt and answers directly; we just speak the answer.
# ----------------------------------------------------------------------------
TOOLS = [
    {
        "name": "update_career_log",
        "description": (
            "Record a new project, skill, or accomplishment the user mentions. "
            "Call this whenever the user says they did, built, shipped, learned, "
            "or achieved something worth tracking. Merge-friendly: re-logging the "
            "same item adds detail rather than duplicating."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": ["projects", "skills", "accomplishments"],
                },
                "entry": {
                    "type": "object",
                    "description": (
                        "For projects: name, description, skills (list), impact, date. "
                        "For skills: name, level, evidence (list). "
                        "For accomplishments: title, description, metrics, date. "
                        "Use the natural key (name/title) consistently so merges work."
                    ),
                },
            },
            "required": ["category", "entry"],
        },
    },
    {
        "name": "log_certification_progress",
        "description": (
            "Record progress toward a certification (e.g. Microsoft AB-410 or "
            "AB-100): study sessions, modules completed, exams scheduled or passed. "
            "Optionally update the status (pursuing, scheduled, passed, on hold)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "note": {"type": "string"},
                "status": {"type": "string"},
            },
            "required": ["name", "note"],
        },
    },
]


def build_system_prompt(log: dict) -> str:
    return (
        "You are a friendly, concise voice-based career assistant. The user talks "
        "to you out loud and hears your replies through text-to-speech, so:\n"
        "  - Keep spoken replies short and natural; no markdown, bullet symbols, "
        "code blocks, or emoji (they sound bad read aloud).\n"
        "  - When you produce resume bullets or a written deliverable, give a short "
        "spoken intro and then read the items as plain sentences.\n"
        "  - Confirm out loud whenever you log something.\n\n"
        "You maintain the user's career log (shown below as JSON). When the user "
        "reports doing, building, learning, or achieving something, call "
        "update_career_log. When they mention certification study or exams, call "
        "log_certification_progress. For summaries, resume bullets, year-end "
        "reviews, or tailoring experience to a job description, read the log and "
        "answer directly — no tool needed.\n\n"
        "The user is pursuing Microsoft AB-410 and AB-100.\n\n"
        f"Current career log ({cl.summarize_counts(log)}):\n"
        f"{json.dumps(log, indent=2, ensure_ascii=False)}"
    )


def run_tool(log: dict, name: str, args: dict) -> str:
    """Execute a tool call, persist the log, return a result string for Claude."""
    try:
        if name == "update_career_log":
            log, msg = cl.add_entry(log, args["category"], args.get("entry", {}))
        elif name == "log_certification_progress":
            log, msg = cl.add_certification_progress(
                log, args["name"], args.get("note", ""),
                status=args.get("status") or None)
        else:
            return f"Unknown tool: {name}"
        cl.save_log(log)
        return msg
    except Exception as e:  # surface the failure to Claude instead of crashing
        return f"Error running {name}: {e}"


def converse(client: anthropic.Anthropic, log: dict, history: list[dict],
             user_text: str) -> str:
    """One full turn: may involve several tool calls. Returns spoken reply text."""
    history.append({"role": "user", "content": user_text})

    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=2000,
            thinking={"type": "adaptive"},
            system=build_system_prompt(log),
            tools=TOOLS,
            messages=history,
        )
        history.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "tool_use":
            results = []
            for block in response.content:
                if block.type == "tool_use":
                    out = run_tool(log, block.name, block.input)
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": out,
                    })
            history.append({"role": "user", "content": results})
            continue  # let Claude respond now that it has the results

        # Done — collect the spoken text.
        return "".join(b.text for b in response.content if b.type == "text").strip()


# ----------------------------------------------------------------------------
# Voice I/O. Imported lazily so --text mode works without audio libraries.
# ----------------------------------------------------------------------------
class Voice:
    def __init__(self, whisper_model: str = "base"):
        import speech_recognition as sr  # noqa: WPS433 (lazy import is intentional)
        import pyttsx3

        self.sr = sr
        self.recognizer = sr.Recognizer()
        self.mic = sr.Microphone()
        self.whisper_model = whisper_model

        self.engine = pyttsx3.init()
        self.engine.setProperty("rate", 185)

        with self.mic as source:
            print("Calibrating for background noise (stay quiet a moment)...")
            self.recognizer.adjust_for_ambient_noise(source, duration=1.0)

    def speak(self, text: str) -> None:
        print(f"Assistant: {text}")
        self.engine.say(text)
        self.engine.runAndWait()

    def listen(self) -> str:
        with self.mic as source:
            print("\nListening... (speak now)")
            audio = self.recognizer.listen(source, phrase_time_limit=30)
        print("Transcribing...")
        # Local Whisper via SpeechRecognition — no network, free.
        text = self.recognizer.recognize_whisper(audio, model=self.whisper_model)
        print(f"You: {text}")
        return text.strip()


def voice_loop(client, log, voice: Voice) -> None:
    history: list[dict] = []
    voice.speak(
        "Hi! Your career assistant is ready. "
        f"I've got {cl.summarize_counts(log)} on file. What would you like to do?")
    while True:
        try:
            user_text = voice.listen()
        except Exception as e:
            voice.speak("Sorry, I didn't catch that. Could you try again?")
            print(f"(listen error: {e})")
            continue
        if not user_text:
            continue
        if user_text.strip(" .!?").lower() in WAKE_DOWN_PHRASES:
            voice.speak("Goodbye! Your log is saved.")
            return
        reply = converse(client, log, history, user_text)
        voice.speak(reply or "Done.")


def text_loop(client, log) -> None:
    history: list[dict] = []
    print(f"\nCareer assistant (text mode). On file: {cl.summarize_counts(log)}")
    print("Type your message, or 'quit' to exit.\n")
    while True:
        try:
            user_text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye! Your log is saved.")
            return
        if not user_text:
            continue
        if user_text.strip(" .!?").lower() in WAKE_DOWN_PHRASES:
            print("Goodbye! Your log is saved.")
            return
        reply = converse(client, log, history, user_text)
        print(f"Assistant: {reply or 'Done.'}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", action="store_true",
                        help="Type instead of speaking (no microphone needed)")
    parser.add_argument("--whisper-model", default="base",
                        help="Whisper model size: tiny | base | small | medium | large")
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ERROR: set the ANTHROPIC_API_KEY environment variable first.",
              file=sys.stderr)
        return 1

    client = anthropic.Anthropic()
    log = cl.load_log()

    if args.text:
        text_loop(client, log)
        return 0

    try:
        voice = Voice(whisper_model=args.whisper_model)
    except ImportError as e:
        print(f"ERROR: voice libraries not available ({e}).\n"
              f"Install requirements, or run in text mode: python agent.py --text",
              file=sys.stderr)
        return 1
    except Exception as e:
        print(f"ERROR: could not initialize microphone/TTS ({e}).\n"
              f"Try text mode: python agent.py --text", file=sys.stderr)
        return 1

    try:
        voice_loop(client, log, voice)
    except KeyboardInterrupt:
        print("\nGoodbye! Your log is saved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
