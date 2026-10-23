"""Telegram review bot: topic -> script -> scene images -> video, with a human approval at each gate.

Long polling, so no port is opened. Only TELEGRAM_USER_ID is answered.
"""
import asyncio
import json
import os
from datetime import datetime, time
from pathlib import Path

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Keyboard, Update
from telegram.ext import (Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, TypeHandler, filters)

import pipeline as p
from tools.gen_images import run as gen_images

POST_REMINDER = "Before posting: YouTube → Altered content = Yes. Instagram/Facebook → AI info on."
TELEGRAM_UPLOAD_LIMIT = 50 * 1024 * 1024

# Which job status each button is valid in; anything else is a stale or double tap.
ALLOWED = {
    "ok": {"drafted"}, "edit": {"drafted"},
    "regen": {"script_ok"}, "prompt": {"script_ok"}, "imgs_ok": {"script_ok"},
    "done": {"rendered"}, "no": {"drafted", "script_ok", "images_ok", "rendered"},
}

OWNER = 0  # set in main()
TOPICS = p.ROOT / "topics.txt"
BUSY: set[str] = set()  # jobs with a step running; JobQueue tasks and handlers must not overlap on one job
USAGE = "Commands: /new <topic>, /status, /retry <job>. Topics in topics.txt start daily."


def cb(action: str, slug: str, n: int | None = None) -> str:
    return f"{action}:{slug}" if n is None else f"{action}:{slug}:{n}"


def allowed(action: str, status: str) -> bool:
    return status in ALLOWED.get(action, set())


def pop_topic(path: Path | None = None) -> str | None:
    path = path or TOPICS
    lines = [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []
    if not lines:
        return None
    path.write_text("".join(l + "\n" for l in lines[1:]), encoding="utf-8")
    return lines[0]


async def send_script(bot, job: Path) -> None:
    slug = job.name
    keyboard = Keyboard([[Button("Approve", callback_data=cb("ok", slug)),
                          Button("Edit", callback_data=cb("edit", slug)),
                          Button("Reject", callback_data=cb("no", slug))]])
    await bot.send_message(OWNER, f"{slug}\n\n{(job / 'script.txt').read_text(encoding='utf-8')}",
                           reply_markup=keyboard)


async def send_scene(bot, job: Path, n: int) -> None:
    image = p.scene_images(job)[n - 1]
    narration = p._scenes(job)["scenes"][n - 1]["narration"]
    keyboard = Keyboard([[Button("Regenerate", callback_data=cb("regen", job.name, n)),
                          Button("New prompt", callback_data=cb("prompt", job.name, n))]])
    await bot.send_photo(OWNER, image.read_bytes(), caption=f"Scene {n}: {narration}"[:1024],
                         reply_markup=keyboard)


async def send_images(bot, job: Path) -> None:
    for n in range(1, len(p.scene_images(job)) + 1):
        await send_scene(bot, job, n)
    keyboard = Keyboard([[Button("Approve all images", callback_data=cb("imgs_ok", job.name)),
                          Button("Reject", callback_data=cb("no", job.name))]])
    await bot.send_message(OWNER, f"{job.name}: approve the images when every scene looks right.",
                           reply_markup=keyboard)


async def send_video(bot, job: Path) -> None:
    video, text = job / "video.mp4", p.caption(job)
    if video.stat().st_size <= TELEGRAM_UPLOAD_LIMIT:
        await bot.send_video(OWNER, video.read_bytes(), caption=text, supports_streaming=True)
    else:
        await bot.send_message(OWNER, f"Video is over Telegram's 50 MB limit; it is at:\n{video}\n\n{text}")
    await bot.send_message(OWNER, POST_REMINDER,
                           reply_markup=Keyboard([[Button("Posted", callback_data=cb("done", job.name))]]))


async def advance(bot, job: Path) -> None:
    """Run automatic steps until the job needs a human, then ask for it."""
    if job.name in BUSY:
        return
    BUSY.add(job.name)
    try:
        while True:
            action = p.next_action(job)
            if action == "await_script":
                if not (job / "script.txt").exists():
                    topic = (job / "topic.txt").read_text(encoding="utf-8")
                    script = await asyncio.to_thread(p.write_script, topic)
                    (job / "script.txt").write_text(script, encoding="utf-8")
                return await send_script(bot, job)
            if action == "make_scenes":
                data = await asyncio.to_thread(p.split_scenes, (job / "script.txt").read_text(encoding="utf-8"))
                (job / "scenes.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            elif action == "make_images":
                await bot.send_message(OWNER, f"{job.name}: generating images…")
                await asyncio.to_thread(gen_images, job / "scenes.json")
            elif action == "await_images":
                return await send_images(bot, job)
            elif action == "render":
                await bot.send_message(OWNER, f"{job.name}: rendering, this takes a few minutes…")
                await asyncio.to_thread(p.render, job)
                if p.get_status(job) != "images_ok":  # rejected while rendering
                    return
                p.set_status(job, "rendered")
            elif action == "await_post":
                return await send_video(bot, job)
            else:
                return
    except p.QuotaError as e:
        await bot.send_message(OWNER, f"{job.name}: {e}. Quota hit, retrying tomorrow.")
    except Exception as e:  # status is unchanged, so /retry resumes from the failed step
        await bot.send_message(OWNER, f"{job.name} failed:\n{e}"[:4000])
    finally:
        BUSY.discard(job.name)


async def regen_scene(bot, job: Path, n: int) -> None:
    if job.name in BUSY:
        return await bot.send_message(OWNER, f"{job.name} is busy; try again in a moment.")
    BUSY.add(job.name)
    try:
        await asyncio.to_thread(gen_images, job / "scenes.json", {n})
        await send_scene(bot, job, n)
    except p.QuotaError as e:
        await bot.send_message(OWNER, f"Scene {n}: {e}. Quota hit, it resets at 00:00 UTC.")
    except Exception as e:
        await bot.send_message(OWNER, f"Scene {n} failed:\n{e}"[:4000])
    finally:
        BUSY.discard(job.name)


def jobs() -> list[Path]:
    return sorted(j for j in p.JOBS.glob("*") if (j / "status").exists())


def stalled(job: Path) -> bool:
    action = p.next_action(job)
    return action in ("make_scenes", "make_images", "render") or (
        action == "await_script" and not (job / "script.txt").exists())


async def guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or update.effective_user.id != OWNER:
        raise ApplicationHandlerStop


async def start_topic(bot, topic: str) -> None:
    await advance(bot, p.new_job(topic))


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(USAGE)


async def cmd_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    topic = " ".join(context.args).strip()
    if not topic:
        return await update.message.reply_text("Usage: /new <topic>")
    context.application.create_task(start_topic(context.bot, topic))


async def cmd_retry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    job = p.JOBS / "".join(context.args).strip()
    if not context.args or not (job / "status").exists():
        return await update.message.reply_text("Usage: /retry <job name from /status>")
    if job.name in BUSY:
        return await update.message.reply_text(f"{job.name} is already running.")
    context.application.create_task(advance(context.bot, job))


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    lines = [f"{j.name}: {p.next_action(j)}" for j in jobs() if p.next_action(j) != "none"]
    await update.message.reply_text("\n".join(lines) or "No open jobs.")


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, slug, *rest = query.data.split(":")
    job = p.JOBS / slug
    if not (job / "status").exists() or not allowed(action, p.get_status(job)):
        return await query.answer("Already handled.")
    await query.answer()
    bot = context.bot
    # Slow steps run as tasks so the bot keeps answering buttons while they work.
    if action == "ok":
        p.set_status(job, "script_ok")
        context.application.create_task(advance(bot, job))
    elif action == "edit":
        context.user_data["await"] = ("script", slug, None)
        await bot.send_message(OWNER, "Send the rewritten script as one message.")
    elif action == "regen":
        context.application.create_task(regen_scene(bot, job, int(rest[0])))
    elif action == "prompt":
        context.user_data["await"] = ("prompt", slug, int(rest[0]))
        await bot.send_message(OWNER, f"Send the new image prompt for scene {rest[0]}.")
    elif action == "imgs_ok":
        p.set_status(job, "images_ok")
        context.application.create_task(advance(bot, job))
    elif action == "done":
        p.set_status(job, "done")
        await bot.send_message(OWNER, f"{slug}: logged as posted.")
    elif action == "no":
        p.set_status(job, "rejected")
        await bot.send_message(OWNER, f"{slug}: rejected.")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.user_data.pop("await", None)
    if not pending:
        return await update.message.reply_text("Use /new <topic>, /status or /retry <job>.")
    kind, slug, n = pending
    job, text = p.JOBS / slug, update.message.text.strip()
    if kind == "script" and allowed("edit", p.get_status(job)):
        (job / "script.txt").write_text(text, encoding="utf-8")
        await send_script(context.bot, job)
    elif kind == "prompt" and allowed("prompt", p.get_status(job)):
        data = p._scenes(job)
        data["scenes"][n - 1]["image_prompt"] = text
        (job / "scenes.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        context.application.create_task(regen_scene(context.bot, job, n))


async def daily(context: ContextTypes.DEFAULT_TYPE) -> None:
    for job in jobs():
        try:
            if stalled(job):
                await advance(context.bot, job)
        except Exception as e:  # one broken job folder must not block new topics
            await context.bot.send_message(OWNER, f"{job.name}: skipped, {e}"[:4000])
    topic = pop_topic()
    if topic:
        await start_topic(context.bot, topic)
    else:
        await context.bot.send_message(OWNER, "topics.txt is empty. Add topics, one per line.")


async def resume_all(context: ContextTypes.DEFAULT_TYPE) -> None:
    for job in jobs():
        await advance(context.bot, job)


def build_app(token: str) -> Application:
    # Default 5 s read / 20 s media timeouts are too short for tens-of-MB video uploads.
    return Application.builder().token(token).read_timeout(60).media_write_timeout(300).build()


def main() -> None:
    global OWNER
    p.load_env()
    OWNER = int(os.environ["TELEGRAM_USER_ID"])
    app = build_app(os.environ["TELEGRAM_BOT_TOKEN"])
    app.add_handler(TypeHandler(Update, guard), group=-1)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("retry", cmd_retry))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    hour, minute = map(int, os.environ.get("DAILY_TIME", "09:00").split(":"))
    app.job_queue.run_daily(daily, time(hour, minute, tzinfo=datetime.now().astimezone().tzinfo))
    app.job_queue.run_once(resume_all, 1)  # after polling starts, so a long render can't block startup
    app.run_polling()


if __name__ == "__main__":
    main()
