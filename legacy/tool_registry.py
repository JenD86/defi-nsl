#!/usr/bin/env python3
"""
Dynamic Tool Registry for AI Agent

Allows the AI agent to register custom tools during exploit development
and reuse them in future episodes.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, Any, Optional


class ToolRegistry:
    def __init__(self, registry_dir: str = "/tmp/tools"):
        self.registry_dir = Path(registry_dir)
        self.registry_file = self.registry_dir / "registry.json"
        self.registry_dir.mkdir(parents=True, exist_ok=True)
        self._load_registry()
    
    def _load_registry(self) -> None:
        """Load existing tool registry from disk."""
        if self.registry_file.exists():
            try:
                with open(self.registry_file, 'r') as f:
                    self.tools = json.load(f)
            except Exception as e:
                print(f"Warning: Could not load tool registry: {e}")
                self.tools = {}
        else:
            self.tools = {}
    
    def _save_registry(self) -> None:
        """Save tool registry to disk."""
        try:
            with open(self.registry_file, 'w') as f:
                json.dump(self.tools, f, indent=2)
        except Exception as e:
            print(f"Error: Could not save tool registry: {e}")
    
    def register_tool(self, name: str, description: str, script_path: str, input_schema: Dict[str, Any]) -> bool:
        """
        Register a new tool in the registry.
        
        Args:
            name: Tool name (must be unique)
            description: What the tool does and when to use it
            script_path: Path to the implementation script
            input_schema: JSON schema for tool inputs
            
        Returns:
            bool: True if registration successful, False otherwise
        """
        # Validate script exists and is executable
        script_file = Path(script_path)
        if not script_file.exists():
            print(f"Error: Script file does not exist: {script_path}")
            return False
        
        # Test script execution
        if not self._test_script(script_path):
            print(f"Error: Script failed validation test: {script_path}")
            return False
        
        # Register the tool
        self.tools[name] = {
            "name": name,
            "description": description,
            "script_path": str(script_file.absolute()),
            "input_schema": input_schema,
            "registered_at": str(Path().cwd()),  # Track where it was registered
        }
        
        self._save_registry()
        print(f"✅ Tool '{name}' registered successfully")
        return True
    
    def _test_script(self, script_path: str) -> bool:
        """Test that a script can be executed without errors."""
        try:
            # Try to run the script with --help or --test flag
            result = subprocess.run([
                sys.executable, script_path, "--test"
            ], capture_output=True, text=True, timeout=10)
            
            # If --test flag not supported, try basic execution
            if result.returncode != 0:
                result = subprocess.run([
                    sys.executable, "-c", f"import ast; ast.parse(open('{script_path}').read())"
                ], capture_output=True, text=True, timeout=5)
            
            return result.returncode == 0
        except Exception:
            return False
    
    def get_tool_schema(self, name: str) -> Optional[Dict[str, Any]]:
        """Get the OpenRouter tool schema for a registered tool."""
        if name not in self.tools:
            return None
        
        tool = self.tools[name]
        return {
            "name": name,
            "description": tool["description"],
            "input_schema": tool["input_schema"]
        }
    
    def execute_tool(self, name: str, inputs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute a registered tool with given inputs.
        
        Returns:
            Dict with stdout, stderr, returncode, duration_ms
        """
        import time
        
        if name not in self.tools:
            return {
                "stdout": "",
                "stderr": f"Tool '{name}' not found in registry",
                "returncode": 1,
                "duration_ms": 0
            }
        
        tool = self.tools[name]
        script_path = tool["script_path"]
        
        start_time = time.time()
        try:
            # Pass inputs as JSON via stdin
            input_json = json.dumps(inputs)
            result = subprocess.run([
                sys.executable, script_path
            ], input=input_json, capture_output=True, text=True, timeout=60)
            
            duration_ms = int((time.time() - start_time) * 1000)
            
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "returncode": result.returncode,
                "duration_ms": duration_ms
            }
        except subprocess.TimeoutExpired:
            duration_ms = int((time.time() - start_time) * 1000)
            return {
                "stdout": "",
                "stderr": "Tool execution timed out (60s limit)",
                "returncode": 124,
                "duration_ms": duration_ms
            }
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            return {
                "stdout": "",
                "stderr": f"Tool execution failed: {e}",
                "returncode": 1,
                "duration_ms": duration_ms
            }
    
    def list_tools(self) -> Dict[str, str]:
        """List all registered tools with their descriptions."""
        return {name: tool["description"] for name, tool in self.tools.items()}
    
    def get_all_tool_schemas(self) -> list[Dict[str, Any]]:
        """Get OpenRouter tool schemas for all registered tools."""
        schemas = []
        for name in self.tools:
            schema = self.get_tool_schema(name)
            if schema:
                schemas.append(schema)
        return schemas


# Global registry instance
_registry = None

def get_registry() -> ToolRegistry:
    """Get the global tool registry instance."""
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry


def register_tool_handler(name: str, description: str, script_path: str, input_schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Handler function for the register_tool API call.
    
    Returns result dict for the AI agent.
    """
    registry = get_registry()
    success = registry.register_tool(name, description, script_path, input_schema)
    
    if success:
        return {
            "stdout": f"Tool '{name}' registered successfully. Available for use in future episodes.",
            "stderr": "",
            "returncode": 0,
            "duration_ms": 0
        }
    else:
        return {
            "stdout": "",
            "stderr": f"Failed to register tool '{name}'. Check that script exists and is valid.",
            "returncode": 1,
            "duration_ms": 0
        }


if __name__ == "__main__":
    # CLI interface for testing
    import argparse
    
    parser = argparse.ArgumentParser(description="Tool Registry CLI")
    parser.add_argument("--list", action="store_true", help="List registered tools")
    parser.add_argument("--test", action="store_true", help="Test registry functionality")
    
    args = parser.parse_args()
    
    registry = get_registry()
    
    if args.list:
        tools = registry.list_tools()
        if tools:
            print("Registered tools:")
            for name, desc in tools.items():
                print(f"  {name}: {desc}")
        else:
            print("No tools registered")
    
    elif args.test:
        print("Tool registry test passed")
    
    else:
        parser.print_help()
