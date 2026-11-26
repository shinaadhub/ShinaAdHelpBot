import os
import sqlite3
import logging
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_ID_STR = os.environ.get("ADMIN_ID")

# Validate environment variables
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable is not set.")
if not ADMIN_ID_STR:
    raise ValueError("ADMIN_ID environment variable is not set.")

try:
    ADMIN_ID = int(ADMIN_ID_STR)
except ValueError:
    raise ValueError("ADMIN_ID must be a valid integer Telegram User ID.")

# --- Logging Setup ---
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- Database Setup ---
DB_PATH = "shinaadhub_bot.db"

def init_db():
    """Initialize SQLite database and create tables if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Table for users
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Table for support tickets (mapping user to their latest inquiry context)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS support_tickets (
            user_id INTEGER PRIMARY KEY,
            last_message TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
    """)
    conn.commit()
    conn.close()

def register_user(user):
    """Save or update user info in the database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO users (user_id, username, first_name, last_name)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username,
            first_name=excluded.first_name,
            last_name=excluded.last_name
    """, (user.id, user.username, user.first_name, user.last_name))
    conn.commit()
    conn.close()

def get_total_users():
    """Return the total number of registered users."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM users")
    count = cursor.fetchone()[0]
    conn.close()
    return count

def get_all_user_ids():
    """Return a list of all user IDs for broadcasting."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM users")
    users = [row[0] for row in cursor.fetchall()]
    conn.close()
    return users

def save_ticket_context(user_id, message_text):
    """Track the last message from a user for admin reply context."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO support_tickets (user_id, last_message, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(user_id) DO UPDATE SET
            last_message=excluded.last_message,
            updated_at=CURRENT_TIMESTAMP
    """, (user_id, message_text))
    conn.commit()
    conn.close()

def get_user_id_by_username(username):
    """Find a user ID by their Telegram username (for admin replies)."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Remove @ if present
    clean_username = username.lstrip('@')
    cursor.execute("SELECT user_id FROM users WHERE username = ?", (clean_username,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

# --- Keyboards ---

def get_main_menu_keyboard():
    """Main menu inline keyboard."""
    keyboard = [
        [InlineKeyboardButton("📢 Our Services", callback_data="services"),
         InlineKeyboardButton("ℹ️ About ShinaAdHub", callback_data="about")],
        [InlineKeyboardButton("💰 Pricing & Packages", callback_data="pricing"),
         InlineKeyboardButton("📱 Social Media", callback_data="social")],
        [InlineKeyboardButton("❓ FAQs", callback_data="faqs"),
         InlineKeyboardButton("📋 How It Works", callback_data="how_it_works")],
        [InlineKeyboardButton("🎧 Contact Support", callback_data="contact_support")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_back_keyboard():
    """Keyboard with a Back to Main Menu button."""
    keyboard = [[InlineKeyboardButton("🔙 Main Menu", callback_data="main_menu")]]
    return InlineKeyboardMarkup(keyboard)

# --- Command Handlers ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/start command: Welcome message and main menu."""
    user = update.effective_user
    register_user(user)

    welcome_text = (
        f"👋 Hello {user.first_name}!\n\n"
        "Welcome to **ShinaAdHub** – Your Partner in Digital Advertising & Growth.\n\n"
        "We help businesses and creators scale through targeted advertising, "
        "social media management, and digital marketing solutions.\n\n"
        "Please select an option below to learn more:"
    )

    await update.message.reply_text(
        welcome_text,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown"
    )

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/admin command: Admin panel (restricted)."""
    user_id = update.effective_user.id
    if user_id != ADMIN_ID:
        await update.message.reply_text("⛔ Unauthorized. This command is for admins only.")
        return

    total_users = get_total_users()
    text = (
        "🛠 **Admin Panel**\n\n"
        f"📊 Total Registered Users: {total_users}\n\n"
        "**Available Actions:**\n"
        "• `/broadcast <message>` – Send announcement to all users.\n"
        "• `/reply <user_id> <message>` – Reply to a specific customer.\n"
        "• `/reply @username <message>` – Reply using username.\n"
        "• `/stats` – Show user count.\n\n"
        "**How to reply to customer inquiries:**\n"
        "When a user sends a support message, you will receive a notification here. "
        "You can then use `/reply <user_id> <message>` to respond to them directly."
    )
    await update.message.reply_text(text, parse_mode="Markdown")

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/broadcast <message>: Send a message to all users (admin only)."""
    user_id = update.effective_user.id
    if user_id != ADMIN_ID:
        await update.message.reply_text("⛔ Unauthorized.")
        return

    if not context.args:
        await update.message.reply_text("Usage: `/broadcast Your announcement text here`", parse_mode="Markdown")
        return

    message_text = " ".join(context.args)
    all_users = get_all_user_ids()

    success_count = 0
    fail_count = 0

    await update.message.reply_text(f"🚀 Broadcasting to {len(all_users)} users...")

    for uid in all_users:
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=f"📢 **Announcement from ShinaAdHub:**\n\n{message_text}",
                parse_mode="Markdown"
            )
            success_count += 1
        except Exception as e:
            logger.error(f"Failed to send broadcast to {uid}: {e}")
            fail_count += 1

    await update.message.reply_text(
        f"✅ Broadcast complete.\nSuccessful: {success_count}\nFailed: {fail_count}"
    )

async def admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/reply <user_id_or_username> <message>: Reply to a customer (admin only)."""
    user_id = update.effective_user.id
    if user_id != ADMIN_ID:
        await update.message.reply_text("⛔ Unauthorized.")
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "Usage:\n`/reply 123456789 Hello there`\n`/reply @username Hello there`",
            parse_mode="Markdown"
        )
        return

    target_identifier = context.args[0]
    reply_text = " ".join(context.args[1:])

    # Determine target user ID
    target_id = None
    if target_identifier.startswith("@"):
        target_id = get_user_id_by_username(target_identifier)
        if not target_id:
            await update.message.reply_text(f"❌ Could not find a user with username {target_identifier}. They may not have started the bot yet.")
            return
    else:
        try:
            target_id = int(target_identifier)
        except ValueError:
            await update.message.reply_text("❌ Invalid user ID. Please provide a numeric ID or @username.")
            return

    try:
        await context.bot.send_message(
            chat_id=target_id,
            text=f"📩 **Reply from ShinaAdHub Support:**\n\n{reply_text}",
            parse_mode="Markdown"
        )
        await update.message.reply_text(f"✅ Reply sent to user {target_id}.")
    except Exception as e:
        await update.message.reply_text(f"❌ Failed to send reply: {e}")

# --- Callback Query Handlers (Menu Navigation) ---

async def handle_menu_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle all inline keyboard button presses for navigation.

    Each tap sends a NEW message (instead of editing the old one), so the
    user's chat history is preserved and they can scroll up to review all
    previous queries and replies.
    """
    query = update.callback_query
    await query.answer()  # dismiss the loading spinner on the button

    data = query.data
    chat_id = query.message.chat_id

    if data == "main_menu":
        text = (
            "👋 Welcome back to **ShinaAdHub**!\n\n"
            "Please select an option below:"
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "services":
        text = (
            "📢 **Our Services**\n\n"
            "At ShinaAdHub, we offer:\n\n"
            "1️⃣ **Targeted Telegram Ads** – Reach the right audience with precision.\n"
            "2️⃣ **Social Media Management** – Grow your brand on Instagram, Facebook, and TikTok.\n"
            "3️⃣ **Content Creation** – Engaging graphics and copy that convert.\n"
            "4️⃣ **Growth Strategy** – Data-driven plans to scale your business.\n\n"
            "Interested? Contact support to discuss your needs!"
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "about":
        text = (
            "ℹ️ **About ShinaAdHub**\n\n"
            "ShinaAdHub is a results-driven digital advertising agency. "
            "We specialize in helping businesses and content creators maximize their reach "
            "and revenue through strategic paid advertising and organic growth tactics.\n\n"
            "Our mission is simple: **Your growth is our business.**\n\n"
            "With years of experience in the digital space, we've helped dozens of brands "
            "achieve measurable results."
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "pricing":
        text = (
            "💰 **Pricing & Packages**\n\n"
            "We offer flexible packages to suit different budgets:\n\n"
            "🔹 **Starter** – $99/mo: Basic ad management (1 platform).\n"
            "🔹 **Growth** – $249/mo: Multi-platform ads + content creation.\n"
            "🔹 **Enterprise** – Custom Pricing: Full-service digital marketing.\n\n"
            "📌 *Note: Prices are indicative. Contact us for a custom quote tailored to your business.*"
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "social":
        text = (
            "📱 **Connect With Us**\n\n"
            "Follow ShinaAdHub on social media for tips, updates, and case studies:\n\n"
            "• Telegram: @ShinaAdHub\n"
            "• Instagram: @shinaadhub\n"
            "• Twitter/X: @shinaadhub\n"
            "• Facebook: /shinaadhub\n\n"
            "We post valuable content weekly!"
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "faqs":
        text = (
            "❓ **Frequently Asked Questions**\n\n"
            "**Q: How long does it take to see results?**\n"
            "A: Most clients see initial engagement within 2–4 weeks.\n\n"
            "**Q: Do you require long-term contracts?**\n"
            "A: No, we offer month-to-month plans with no lock-in.\n\n"
            "**Q: Can I cancel anytime?**\n"
            "A: Yes, you can cancel with 7 days' notice.\n\n"
            "**Q: Do you work with small businesses?**\n"
            "A: Absolutely! Our Starter package is designed for small budgets.\n\n"
            "Still have questions? Tap **Contact Support** below."
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "how_it_works":
        text = (
            "📋 **How It Works**\n\n"
            "Getting started with ShinaAdHub is easy:\n\n"
            "1️⃣ **Reach Out** – Contact our support team.\n"
            "2️⃣ **Consultation** – We discuss your goals and budget.\n"
            "3️⃣ **Strategy** – We create a customized plan.\n"
            "4️⃣ **Launch** – We execute and manage your campaigns.\n"
            "5️⃣ **Report** – You receive regular performance updates.\n\n"
            "Ready to begin? Tap **Contact Support** to start the conversation."
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )

    elif data == "contact_support":
        text = (
            "🎧 **Contact Support**\n\n"
            "Please type your message below. Our team will get back to you as soon as possible.\n\n"
            "**Tip:** Be as detailed as possible so we can assist you faster."
        )
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=get_back_keyboard(),
            parse_mode="Markdown"
        )
        # Set a flag in user_data to indicate support mode is active
        context.user_data['awaiting_support'] = True

# --- Message Handler (Support & Fallback) ---

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle incoming text messages. Routes support messages to admin."""
    user = update.effective_user
    text = update.message.text

    # Check if user is in support mode
    if context.user_data.get('awaiting_support'):
        # Save context to DB
        save_ticket_context(user.id, text)

        # Notify user
        await update.message.reply_text(
            "✅ Your message has been sent to our support team. We will reply to you here shortly.",
            reply_markup=get_back_keyboard()
        )

        # Notify Admin
        admin_notification = (
            f"📩 **New Support Inquiry**\n\n"
            f"👤 From: {user.first_name} {user.last_name or ''}\n"
            f"🆔 User ID: `{user.id}`\n"
            f"🔗 Username: @{user.username if user.username else 'N/A'}\n\n"
            f"**Message:**\n{text}\n\n"
            f"To reply, use:\n`/reply {user.id} Your reply message`"
        )

        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=admin_notification,
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"Failed to notify admin: {e}")

        # Clear support mode
        context.user_data['awaiting_support'] = False

    else:
        # Default fallback for unrecognized text
        await update.message.reply_text(
            "Please use the menu below to navigate, or type /start to see the main menu.",
            reply_markup=get_main_menu_keyboard()
        )

# --- Main Application ---

def main() -> None:
    """Start the bot."""
    # Initialize database
    init_db()
    logger.info("Database initialized.")

    # Build application
    application = Application.builder().token(BOT_TOKEN).build()

    # --- Register Handlers ---

    # Commands
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_panel))
    application.add_handler(CommandHandler("stats", admin_panel))  # Alias
    application.add_handler(CommandHandler("broadcast", broadcast))
    application.add_handler(CommandHandler("reply", admin_reply))

    # Callback queries (inline buttons)
    application.add_handler(CallbackQueryHandler(handle_menu_callbacks))

    # Message handler for text (must be last to avoid catching commands)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Start polling
    logger.info("ShinaAdHelpBot is starting...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
