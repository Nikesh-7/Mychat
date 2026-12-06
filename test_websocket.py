import asyncio
import getpass
import json
from urllib.parse import quote

import httpx
import websockets

BASE_URL = "http://127.0.0.1:8000"
WS_URL = "ws://127.0.0.1:8000/ws"

async def login(client, email):
    password = getpass.getpass(f"Enter password for {email}: ")

    response = await client.post(
        f"{BASE_URL}/auth/login",
        json={"email": email, "password": password}
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"Login failed for {email}: "
            f"{response.status_code} - {response.text}"
        )

    token = response.json().get("access_token")
    if not token:
        raise RuntimeError(f"No access_token returned for {email}")

    print(f"Login successful: {email}")
    return token

async def main():
    async with httpx.AsyncClient() as client:
        token2 = await login(client, "friend@example.com")
        token3 = await login(client, "chattester@example.com")

    url2 = f"{WS_URL}?token={quote(token2, safe='')}"
    url3 = f"{WS_URL}?token={quote(token3, safe='')}"

    async with websockets.connect(url2) as user2:
        print("User 2 WebSocket connected")

        async with websockets.connect(url3) as user3:
            print("User 3 WebSocket connected")

            message = {
                "receiver_id": 2,
                "content": "Hello from MyChat real-time test!"
            }

            await user3.send(json.dumps(message))
            print("Message sent from User 3 to User 2")

            sender_response = json.loads(await asyncio.wait_for(
                user3.recv(), timeout=10
            ))

            receiver_response = json.loads(await asyncio.wait_for(
                user2.recv(), timeout=10
            ))

            print("\n--- SENDER RESPONSE ---")
            print(json.dumps(sender_response, indent=2))

            print("\n--- RECEIVER RESPONSE ---")
            print(json.dumps(receiver_response, indent=2))

            if (
                sender_response.get("content") == message["content"]
                and receiver_response.get("content") == message["content"]
                and receiver_response.get("sender_id") == 3
            ):
                print("\nSUCCESS: Real-time chat is working!")
            else:
                print("\nFAILED: Responses did not match.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as error:
        print(f"\nTEST ERROR: {error}")


