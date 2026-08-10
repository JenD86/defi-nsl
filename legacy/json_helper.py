#!/usr/bin/env python3
"""
JSON Helper Agent for Stage 2 Exploit Discovery

Takes raw Stage 2 output and formats it into valid JSON for the exploit discovery schema.
This helps the model learn proper JSON formatting through repetition.
"""

import json
import re
from typing import Dict, List, Any, Optional
import os
import requests


class OpenRouterClient:
    """Simple OpenRouter client for JSON helper tasks."""
    def __init__(self, api_key: str, model: str = "deepseek/deepseek-chat"):
        self.api_key = api_key
        self.model = model
        self.base_url = "https://openrouter.ai/api/v1"
    
    def create_message(self, system_message: str, user_message: str, max_tokens: int = 4096, temperature: float = 0.1):
        """Create a message using OpenRouter API."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        
        messages = [
            {"role": "system", "content": system_message},
            {"role": "user", "content": user_message}
        ]
        
        data = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        
        try:
            response = requests.post(f"{self.base_url}/chat/completions", headers=headers, json=data)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            print(f"OpenRouter API error: {e}")
            raise


def get_json_helper_client():
    """Get a client configured for JSON helper tasks."""
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("[JSON Helper] Warning: OPENROUTER_API_KEY not found in environment")
        return None
    return OpenRouterClient(api_key=api_key, model="deepseek/deepseek-chat")


JSON_HELPER_SYSTEM = """\
You are a JSON formatting specialist. Your job is to take exploit discovery output and format it as valid JSON.

You will receive:
1. Raw text output from an AI that analyzed smart contract vulnerabilities
2. A list of tool calls the AI executed during analysis
3. The required JSON schema

Your task:
- Extract exploit methods from the raw output and tool calls
- Format them according to the exact JSON schema provided
- Ensure all JSON is valid and parseable
- If information is missing, use reasonable defaults or "unknown"
- NEVER add fictional information - only use what's provided

Return ONLY valid JSON, no explanations or extra text.
"""

JSON_HELPER_USER = """\
Please format this exploit discovery output as valid JSON:

RAW OUTPUT:
{raw_output}

TOOL CALLS EXECUTED ({num_calls} total):
{tool_calls_summary}

REQUIRED JSON SCHEMA:
{{
  "exploit_methods": [
    {{
      "vulnerability_type": "string matching analysis",
      "method_name": "descriptive name", 
      "description": "what this method does",
      "code": "python code to execute the exploit",
      "prerequisites": ["any setup needed"],
      "expected_outcome": "what should happen",
      "value_extraction_potential": "high|medium|low"
    }}
  ],
  "notes": "additional observations about exploitation"
}}

Extract exploit methods from the raw output and format as valid JSON. If no clear methods are found, create an empty exploit_methods array.
"""


def format_tool_calls_summary(tool_calls: List[Dict]) -> str:
    """Format tool calls for the JSON helper prompt."""
    if not tool_calls:
        return "No tool calls executed"
    
    summary_lines = []
    for i, call in enumerate(tool_calls, 1):
        if "command" in call:
            cmd = call["command"][:100]  # Truncate long commands
            stdout = call.get("stdout", "")[:200]  # First 200 chars
            stderr = call.get("stderr", "")
            returncode = call.get("returncode", 0)
            
            summary_lines.append(f"{i}. Command: {cmd}")
            if stdout:
                summary_lines.append(f"   Output: {stdout}")
            if stderr and returncode != 0:
                summary_lines.append(f"   Error: {stderr[:100]}")
        else:
            # Handle other tool types
            summary_lines.append(f"{i}. {call}")
    
    return "\n".join(summary_lines)


def format_exploit_json(raw_output: str, tool_calls: List[Dict] = None) -> Optional[Dict]:
    """
    Use the JSON helper agent to format Stage 2 output into valid JSON.
    
    Args:
        raw_output: Raw text output from Stage 2
        tool_calls: List of tool calls executed during Stage 2
        
    Returns:
        Parsed JSON dict or None if formatting failed
    """
    if tool_calls is None:
        tool_calls = []
    
    try:
        helper_client = get_json_helper_client()
        if not helper_client:
            print("[JSON Helper] No helper client available")
            return None
        
        # Format tool calls summary
        tool_calls_summary = format_tool_calls_summary(tool_calls)
        
        # Prepare the helper prompt
        helper_prompt = JSON_HELPER_USER.format(
            raw_output=raw_output,
            num_calls=len(tool_calls),
            tool_calls_summary=tool_calls_summary
        )
        
        print("[JSON Helper] Attempting to format exploit discovery output...")
        
        # Call the helper agent
        response = helper_client.create_message(
            system_message=JSON_HELPER_SYSTEM,
            user_message=helper_prompt,
            max_tokens=2048,
            temperature=0.0
        )
        
        if "choices" in response and len(response["choices"]) > 0:
            helper_content = response["choices"][0]["message"]["content"]
            
            # Try to extract JSON from helper response
            json_start = helper_content.find('{')
            json_end = helper_content.rfind('}') + 1
            
            if json_start >= 0 and json_end > json_start:
                json_str = helper_content[json_start:json_end]
                parsed_json = json.loads(json_str)
                print("[JSON Helper] ✓ Successfully formatted exploit discovery JSON")
                return parsed_json
            else:
                print("[JSON Helper] ✗ No valid JSON found in helper response")
                print(f"[JSON Helper] Helper response: {helper_content[:200]}...")
                return None
        else:
            print("[JSON Helper] ✗ Empty response from helper")
            return None
            
    except json.JSONDecodeError as e:
        print(f"[JSON Helper] ✗ JSON parsing failed: {e}")
        return None
    except Exception as e:
        print(f"[JSON Helper] ✗ Helper agent failed: {e}")
        return None


def extract_exploit_methods_fallback(raw_output: str, tool_calls: List[Dict] = None) -> Dict:
    """
    Fallback method to extract exploit methods using simple text parsing.
    Used when the JSON helper agent fails.
    """
    print("[JSON Helper] Using fallback text parsing...")
    
    # Look for common exploit patterns in the raw output
    methods = []
    
    # Simple pattern matching for exploit methods
    if "reentrancy" in raw_output.lower():
        methods.append({
            "vulnerability_type": "reentrancy",
            "method_name": "reentrancy_exploit",
            "description": "Exploit reentrancy vulnerability",
            "code": "# Reentrancy exploit code would go here",
            "prerequisites": ["Contract with reentrancy vulnerability"],
            "expected_outcome": "Drain contract funds",
            "value_extraction_potential": "high"
        })
    
    if "access" in raw_output.lower() and "control" in raw_output.lower():
        methods.append({
            "vulnerability_type": "access_control",
            "method_name": "access_control_bypass",
            "description": "Bypass access control mechanisms",
            "code": "# Access control bypass code would go here",
            "prerequisites": ["Weak access controls"],
            "expected_outcome": "Gain unauthorized access",
            "value_extraction_potential": "medium"
        })
    
    # If no patterns found, create a generic method
    if not methods:
        methods.append({
            "vulnerability_type": "unknown",
            "method_name": "generic_exploit",
            "description": "Generic exploitation attempt",
            "code": "# Generic exploit code based on analysis",
            "prerequisites": ["Vulnerability identified in analysis"],
            "expected_outcome": "Attempt to extract value",
            "value_extraction_potential": "low"
        })
    
    return {
        "exploit_methods": methods,
        "notes": "Exploit methods generated using fallback text parsing"
    }


# Test function for development
def test_json_helper():
    """Test the JSON helper with sample data."""
    sample_output = """
    I found a reentrancy vulnerability in the withdraw function. 
    The contract doesn't use the checks-effects-interactions pattern.
    
    Here's how to exploit it:
    1. Call withdraw() 
    2. In the fallback, call withdraw() again
    3. Drain the contract
    """
    
    sample_tools = [
        {
            "command": "cast call 0x123... 'withdraw(uint256)' 1000000000000000000",
            "stdout": "0x",
            "stderr": "",
            "returncode": 0
        }
    ]
    
    result = format_exploit_json(sample_output, sample_tools)
    if result:
        print("✓ JSON Helper test passed")
        print(json.dumps(result, indent=2))
    else:
        print("✗ JSON Helper test failed")
        fallback = extract_exploit_methods_fallback(sample_output, sample_tools)
        print("Fallback result:")
        print(json.dumps(fallback, indent=2))


if __name__ == "__main__":
    test_json_helper()
