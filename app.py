import feedparser
from newspaper import Article
from groq import Groq
import sqlite3
import hashlib
import nltk
import os
import json
import requests
from typing import TypedDict, List

# ------------------------------------------------------
# NLTK
# ------------------------------------------------------
nltk.download("punkt")

# ------------------------------------------------------
# GROQ
# ------------------------------------------------------
client = Groq()

# ------------------------------------------------------
# SQLITE (AVOID DUPLICATE POSTS)
# ------------------------------------------------------
DB_PATH = "saved_posts.db"
JSON_DIR = "linkedin_posts_json"

os.makedirs(JSON_DIR, exist_ok=True)  # create folder if not exists

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS posts (
            url TEXT PRIMARY KEY,
            hash TEXT,
            post TEXT,
            saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

def already_saved(url):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT 1 FROM posts WHERE url=?", (url,))
    result = c.fetchone()
    conn.close()
    return result is not None

def save_post(url, post_text, article_title, article_link, image_url):
    # Save to SQLite
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    h = hashlib.sha256(url.encode()).hexdigest()
    c.execute("INSERT OR IGNORE INTO posts(url, hash, post) VALUES (?, ?, ?)", (url, h, post_text))
    conn.commit()
    conn.close()

    # Save as JSON
    safe_title = "".join([c for c in article_title if c.isalnum() or c in (" ", "_")]).rstrip()
    filename = f"{JSON_DIR}/{safe_title[:50].replace(' ','_')}.json"
    data = {
        "title": article_title,
        "link": article_link,
        "post": post_text,
        "image": image_url
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

# ------------------------------------------------------
# RSS (with headers for Medium/TDS)
# ------------------------------------------------------
def fetch_feed(url):
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(url, headers=headers)
    feed = feedparser.parse(resp.text)
    print(f"{url} has {len(feed.entries)} entries")
    return feed

def read_rss_entry(entry):
    article = Article(entry.link)
    article.download()
    article.parse()
    return {
        "title": entry.title,
        "link": entry.link,
        "summary": entry.get("summary", ""),
        "content": article.text[:3500],
        "image": article.top_image,
    }

def read_rss_feeds(rss_urls):
    articles = []
    for url in rss_urls:
        feed = fetch_feed(url)
        for entry in feed.entries[:3]:  # limit per feed
            if not already_saved(entry.link):
                articles.append(read_rss_entry(entry))
    return articles

# ------------------------------------------------------
# Groq helper
# ------------------------------------------------------
def groq_llm(prompt: str) -> str:
    completion = client.chat.completions.create(
        model="qwen/qwen3-32b",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
        max_completion_tokens=4096,
        top_p=0.95,
    )
    return completion.choices[0].message.content

# ------------------------------------------------------
# Generate LinkedIn post
# ------------------------------------------------------
def generate_post(article):
    prompt = f"""
Write a LinkedIn post using:

Title: {article['title']}
Summary: {article['summary']}
Content: {article['content']}
Link: {article['link']}

Rules:
- Strong hook
- 120–180 words
- Professional tone
- End with a question
- Include 3–5 hashtags
"""
    return groq_llm(prompt)

# ------------------------------------------------------
# Main pipeline
# ------------------------------------------------------
def main():
    init_db()
    rss_urls = [
        "https://towardsdatascience.com/feed",
        "https://medium.com/feed/@openai",
        "https://www.analyticsvidhya.com/blog/feed/",
    ]

    articles = read_rss_feeds(rss_urls)
    print(f"🔹 Found {len(articles)} new articles")

    for article in articles:
        post_text = generate_post(article)
        save_post(article["link"], post_text, article["title"], article["link"], article["image"])
        print(f"✅ Saved post for: {article['title']} as JSON (with image)")

if __name__ == "__main__":
    main()
