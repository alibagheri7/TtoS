#!/usr/bin/env python3
"""
Quick test to check if kokoro_onnx package data is properly bundled in PyInstaller build.
This focuses only on the specific issue without running the full smoke test.
"""

import os
import sys
from pathlib import Path

def test_kokoro_bundling():
    """Test if kokoro_onnx package data is available in the PyInstaller bundle."""
    
    # Check if we're running from the frozen PyInstaller bundle
    if getattr(sys, 'frozen', False):
        app_dir = Path(sys.executable).parent
        print(f"[FROZEN] Running from PyInstaller bundle: {app_dir}")
        
        # Check if we can import kokoro_onnx
        try:
            import kokoro_onnx
            print(f"✅ kokoro_onnx imported successfully from: {kokoro_onnx.__file__}")
        except ImportError as e:
            print(f"❌ Failed to import kokoro_onnx: {e}")
            return False
            
        # Check if tokenizer.json is accessible
        try:
            from kokoro_onnx import tokenizer
            print(f"✅ kokoro_onnx.tokenizer imported successfully")
            
            # Try to access the tokenizer data
            tokenizer_data = tokenizer.get_tokenizer()
            print(f"✅ Tokenizer data loaded successfully: {type(tokenizer_data)}")
            return True
            
        except Exception as e:
            print(f"❌ Failed to load tokenizer data: {e}")
            print(f"   Error type: {type(e).__name__}")
            
            # Try to find where kokoro_onnx data should be
            try:
                import kokoro_onnx
                kokoro_path = Path(kokoro_onnx.__file__).parent
                print(f"   kokoro_onnx package location: {kokoro_path}")
                
                # List contents
                if kokoro_path.exists():
                    print(f"   Contents of kokoro_onnx package:")
                    for item in kokoro_path.iterdir():
                        print(f"     - {item.name}")
                        
                # Check for tokenizer.json specifically
                tokenizer_json = kokoro_path / "tokenizer.json"
                print(f"   tokenizer.json exists: {tokenizer_json.exists()}")
                
            except Exception as inner_e:
                print(f"   Failed to inspect kokoro_onnx location: {inner_e}")
            
            return False
    
    else:
        print("[SOURCE] Running from source code - this test is for PyInstaller bundles only")
        print("To test the PyInstaller bundle, run:")
        print("  dist/TtoS/TtoS.exe (or run this script via the bundled Python)")
        return None

def main():
    print("=== Kokoro ONNX Package Data Bundling Test ===")
    result = test_kokoro_bundling()
    
    if result is True:
        print("\n✅ SUCCESS: kokoro_onnx package data is properly bundled!")
        sys.exit(0)
    elif result is False:
        print("\n❌ FAILURE: kokoro_onnx package data is missing or inaccessible!")
        sys.exit(1)
    else:
        print("\n⚠️  Test skipped - not running from PyInstaller bundle")
        sys.exit(2)

if __name__ == "__main__":
    main()
