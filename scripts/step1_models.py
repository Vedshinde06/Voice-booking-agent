#!/usr/bin/env python
"""
Step 1: Get NVIDIA NIM model list and pick candidates.
"""
import asyncio
import os
import sys
sys.path.insert(0, 'F:\\Projects\\Booking_agent')

import httpx
from app.core.config import get_settings


async def main():
    settings = get_settings()
    
    print("=" * 60)
    print("STEP 1: NVIDIA NIM MODEL LIST")
    print("=" * 60)
    
    headers = {
        "Authorization": f"Bearer {settings.nvidia_api_key}",
    }
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(
                f"{settings.nvidia_base_url}/models",
                headers=headers
            )
            response.raise_for_status()
            data = response.json()
            
            models = data.get("data", [])
            print(f"\nTotal models available: {len(models)}")
            print("\nAll model IDs:")
            for m in models:
                print(f"  {m.get('id', 'unknown')}")
            
            # Filter for chat/instruct models that support tool calling
            # Look for smaller/faster models: nano, mini, super, 8b, 9b, 12b, 20b, 32b, 49b, 70b
            # Skip embedding, reward, vision-only, safety models
            candidates = []
            current_model = "nvidia/nemotron-3-ultra-550b-a55b"
            
            for m in models:
                model_id = m.get('id', '')
                if not model_id:
                    continue
                
                # Skip non-chat models
                skip_keywords = ['embedding', 'reward', 'vision', 'safety', 'moderation', 'guard', 'rerank']
                if any(kw in model_id.lower() for kw in skip_keywords):
                    continue
                
                # Look for smaller/faster models
                size_keywords = ['nano', 'mini', 'super', '8b', '9b', '12b', '20b', '32b', '49b', '70b']
                if any(kw in model_id.lower() for kw in size_keywords):
                    if model_id != current_model:
                        candidates.append(model_id)
            
            # Always include nemotron-3-super-120b-a12b if available
            super_model = "nvidia/nemotron-3-super-120b-a12b"
            if super_model in [m.get('id') for m in models] and super_model not in candidates:
                candidates.append(super_model)
            
            print(f"\n{'='*60}")
            print("SELECTED CANDIDATES (up to 4 besides current):")
            print(f"{'='*60}")
            
            # Pick up to 4 candidates
            selected = candidates[:4]
            for i, c in enumerate(selected, 1):
                print(f"  {i}. {c}")
            
            if not selected:
                print("  No smaller/faster candidates found!")
            
            print(f"\nCurrent model: {current_model}")
            print(f"Total models to test: {len(selected) + 1}")
            
        except Exception as e:
            print(f"Error fetching models: {e}")


if __name__ == "__main__":
    asyncio.run(main())