#!/usr/bin/env python3
"""
Simple test to verify kokoro_onnx works in the installed TtoS application.
This runs a minimal kokoro test using the actual installed app.
"""

import sys
import subprocess
import tempfile
from pathlib import Path

def test_kokoro_in_installed_app():
    """Test kokoro functionality by running the actual TtoS executable."""
    
    # Find the installer
    installer_path = Path("install_app/inno/TtoS-Setup-0.1.13.exe")
    if not installer_path.exists():
        print(f"❌ Installer not found: {installer_path}")
        return False
    
    print("🧪 Testing kokoro functionality via TtoS app...")
    
    # Create a simple Python script that tests kokoro import
    test_script = '''
import sys
import os
print(f"Python executable: {sys.executable}")
print(f"Frozen: {getattr(sys, 'frozen', False)}")

try:
    import kokoro_onnx
    print("SUCCESS: kokoro_onnx imported successfully")
    
    # Try to access tokenizer
    from kokoro_onnx import tokenizer
    print("SUCCESS: kokoro_onnx.tokenizer imported successfully")
    
    # Test tokenizer functionality
    tok = tokenizer.get_tokenizer()
    print(f"SUCCESS: Tokenizer loaded: {type(tok)}")
    
    # Test basic tokenization
    test_text = "Hello world"
    tokens = tok.encode(test_text)
    print(f"SUCCESS: Tokenization works: '{test_text}' -> {len(tokens)} tokens")
    
    print("SUCCESS: Kokoro is working properly!")
    
except Exception as e:
    print(f"ERROR: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)
'''
    
    # Write test script to temp file
    with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False, encoding='utf-8') as f:
        f.write(test_script)
        test_script_path = f.name
    
    try:
        # Run the test using the bundled TtoS.exe from dist directory
        ttos_exe = Path("dist/TtoS/TtoS.exe")
        if not ttos_exe.exists():
            print(f"❌ TtoS.exe not found at {ttos_exe}")
            return False
        
        print(f"🚀 Running test with: {ttos_exe}")
        
        # Execute the test script using TtoS.exe
        result = subprocess.run([
            str(ttos_exe), test_script_path
        ], capture_output=True, text=True, timeout=30)
        
        print("--- Test Output ---")
        print(result.stdout)
        if result.stderr:
            print("--- Test Errors ---")
            print(result.stderr)
        
        if result.returncode == 0:
            print("✅ Test completed successfully!")
            return True
        else:
            print(f"❌ Test failed with exit code: {result.returncode}")
            return False
            
    except subprocess.TimeoutExpired:
        print("❌ Test timed out")
        return False
    except Exception as e:
        print(f"❌ Error running test: {e}")
        return False
    finally:
        # Clean up temp file
        try:
            Path(test_script_path).unlink()
        except:
            pass

def main():
    print("=== Kokoro Functionality Test (PyInstaller Bundle) ===")
    
    success = test_kokoro_in_installed_app()
    
    if success:
        print("\n🎉 SUCCESS: Kokoro is working in the TtoS application!")
    else:
        print("\n💥 FAILURE: Kokoro is not working properly!")
        print("\nThis means the PyInstaller spec needs to be fixed to include kokoro_onnx data files.")
    
    return success

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
