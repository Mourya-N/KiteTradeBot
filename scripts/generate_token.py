"""Helper script to generate a daily Kite Connect access_token from a request_token

and automatically update the .env file.
"""

import os
import re
from urllib.parse import urlparse, parse_qs
from kiteconnect import KiteConnect
from dotenv import load_dotenv

dot_env_candidate = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
env_candidate = os.path.join(os.path.dirname(os.path.dirname(__file__)), "env")
ENV_PATH = dot_env_candidate if os.path.exists(dot_env_candidate) else env_candidate

# Load environment
load_dotenv(ENV_PATH)

API_KEY = os.getenv("KITE_API_KEY")
API_SECRET = os.getenv("KITE_API_SECRET")


def update_env_file(key: str, value: str):
    """Updates or adds a key-value pair in .env file."""
    if not os.path.exists(ENV_PATH):
        # Create from example if .env doesn't exist
        example_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env.example")
        if os.path.exists(example_path):
            with open(example_path, "r", encoding="utf-8") as f:
                content = f.read()
        else:
            content = ""
        with open(ENV_PATH, "w", encoding="utf-8") as f:
            f.write(content)

    with open(ENV_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()

    updated = False
    new_lines = []
    pattern = re.compile(rf"^{key}\s*=.*")

    for line in lines:
        if pattern.match(line):
            new_lines.append(f"{key}={value}\n")
            updated = True
        else:
            new_lines.append(line)

    if not updated:
        new_lines.append(f"\n{key}={value}\n")

    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(new_lines)


def main():
    print("=" * 65)
    print("  Zerodha Kite Connect - Daily Access Token Generator")
    print("=" * 65)

    api_key = API_KEY
    api_secret = API_SECRET

    if not api_key or api_key == "your_api_key_here":
        api_key = input("Enter your KITE_API_KEY: ").strip()
        update_env_file("KITE_API_KEY", api_key)

    if not api_secret or api_secret == "your_api_secret_here":
        api_secret = input("Enter your KITE_API_SECRET: ").strip()
        update_env_file("KITE_API_SECRET", api_secret)

    kite = KiteConnect(api_key=api_key)
    login_url = kite.login_url()

    print("\nStep 1: Open this URL in your web browser:")
    print(f"\n  👉 {login_url}\n")
    print("Step 2: Log in with your Zerodha Kite credentials + TOTP.")
    print("Step 3: After login, copy either the `request_token` or the full redirected URL.")

    user_input = input("\nPaste request_token or redirected URL here: ").strip()

    # Extract request_token if user pasted full URL
    if "request_token=" in user_input:
        parsed = urlparse(user_input)
        params = parse_qs(parsed.query)
        request_token = params.get("request_token", [None])[0]
    else:
        request_token = user_input

    if not request_token:
        print("❌ Error: No request token provided.")
        return

    print("\nGenerating session with Kite API...")
    try:
        data = kite.generate_session(request_token=request_token, api_secret=api_secret)
        access_token = data["access_token"]
        user_name = data.get("user_name", "User")
        user_id = data.get("user_id", "")

        print(f"✅ Success! Logged in as: {user_name} ({user_id})")
        print(f"🔑 Access Token: {access_token}")

        # Update .env
        update_env_file("KITE_ACCESS_TOKEN", access_token)
        print("💾 Automatically saved KITE_ACCESS_TOKEN to .env!")
        print("You can now run: python main.py")
    except Exception as e:
        print(f"❌ Failed to generate access token: {e}")


if __name__ == "__main__":
    main()
