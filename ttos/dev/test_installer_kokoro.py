#!/usr/bin/env python3
"""
Quick test to verify kokoro_onnx package data is included in the TtoS installer.
This extracts the installer temporarily and checks for the specific files.
"""

import os
import sys
import tempfile
import subprocess
from pathlib import Path

def test_installer_kokoro_bundling():
    """Test if kokoro_onnx package data is bundled in the installer."""
    
    # Find the installer
    installer_path = Path("install_app/inno/TtoS-Setup-0.1.13.exe")
    if not installer_path.exists():
        print(f"❌ Installer not found: {installer_path}")
        return False
    
    print(f"📦 Testing installer: {installer_path}")
    print(f"   Installer size: {installer_path.stat().st_size / (1024*1024):.1f} MB")
    
    # Create temp directory for extraction
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        print(f"🔍 Extracting to temp dir: {temp_path}")
        
        try:
            # Use 7-zip or similar to extract the installer contents
            # First try with built-in Windows expand command
            result = subprocess.run([
                "powershell", "-Command", 
                f"Start-Process -FilePath '{installer_path.absolute()}' -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /DIR=\"{temp_path}\"' -Wait"
            ], capture_output=True, text=True, timeout=60)
            
            if result.returncode != 0:
                print(f"❌ Failed to extract installer: {result.stderr}")
                return False
                
        except subprocess.TimeoutExpired:
            print("❌ Installer extraction timed out")
            return False
        except Exception as e:
            print(f"❌ Error extracting installer: {e}")
            return False
        
        # Check for TtoS.exe
        ttos_exe = temp_path / "TtoS.exe"
        if not ttos_exe.exists():
            print(f"❌ TtoS.exe not found in extracted installer")
            return False
        
        print(f"✅ Found TtoS.exe: {ttos_exe}")
        
        # Check for _internal directory (PyInstaller bundle structure)
        internal_dir = temp_path / "_internal"
        if not internal_dir.exists():
            print(f"❌ _internal directory not found")
            return False
        
        print(f"✅ Found _internal directory: {internal_dir}")
        
        # Look for kokoro_onnx related files
        kokoro_files_found = []
        tokenizer_json_found = False
        
        # Search for kokoro_onnx files recursively
        for file_path in temp_path.rglob("*"):
            if "kokoro" in file_path.name.lower():
                kokoro_files_found.append(str(file_path.relative_to(temp_path)))
                
            if file_path.name == "tokenizer.json":
                tokenizer_json_found = True
                print(f"✅ Found tokenizer.json: {file_path.relative_to(temp_path)}")
        
        if kokoro_files_found:
            print(f"✅ Found {len(kokoro_files_found)} kokoro-related files:")
            for f in kokoro_files_found[:10]:  # Show first 10
                print(f"   - {f}")
            if len(kokoro_files_found) > 10:
                print(f"   ... and {len(kokoro_files_found) - 10} more")
        else:
            print("❌ No kokoro-related files found in installer")
        
        if tokenizer_json_found:
            print("✅ tokenizer.json is bundled in the installer!")
            return True
        else:
            print("❌ tokenizer.json is NOT bundled in the installer!")
            return False

def main():
    print("=== TtoS Installer Kokoro Bundling Test ===")
    
    if not Path("install_app/inno/TtoS-Setup-0.1.13.exe").exists():
        print("❌ Installer not found. Please build the installer first.")
        sys.exit(1)
    
    success = test_installer_kokoro_bundling()
    
    if success:
        print("\n🎉 SUCCESS: Kokoro package data is properly bundled in the installer!")
        sys.exit(0)
    else:
        print("\n💥 FAILURE: Kokoro package data is missing from the installer!")
        print("\nSuggested fixes:")
        print("1. Check if PyInstaller spec includes kokoro_onnx data")
        print("2. Rebuild PyInstaller bundle with --clean")
        print("3. Rebuild installer")
        sys.exit(1)

if __name__ == "__main__":
    main()
