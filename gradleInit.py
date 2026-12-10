#!/usr/bin/env python3
"""
gradleInit.py - Modern Kotlin/Gradle Project Initializer

Architecture: Core + Optional Modules
- Core features embedded (~1200 lines)
- Optional modules from ~/.gradleInit/modules/ (~600 lines)
- Git required for templates (already a requirement)
- Modules auto-download on demand

Version: 1.14.0
Author: Urs Stotz
License: MIT
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any

# ============================================================================
# Version & Constants
# ============================================================================

SCRIPT_VERSION = "1.14.0"
MODULES_REPO = "https://github.com/stotz/gradleInitModules.git"
TEMPLATES_REPO = "https://github.com/stotz/gradleInitTemplates.git"
SELF_REPO = "https://github.com/stotz/gradleInit.git"
SELF_REPO_SLUG = "stotz/gradleInit"  # owner/name for the GitHub API and raw URLs
MODULES_VERSION = "main"  # Use main branch

# Platform detection
IS_WINDOWS = sys.platform.startswith('win')

# Scoop detection
SCOOP_DIR = os.environ.get('SCOOP')
SCOOP_SHIMS_DIR = os.path.join(SCOOP_DIR, 'shims') if SCOOP_DIR else None

# Default Gradle version
DEFAULT_GRADLE_VERSION = "9.9.3"
GRADLE_VERSIONS_URL = "https://services.gradle.org/versions/all"

# Default project values for a fresh config; also used as fallbacks when an older
# config file predates a key. Single source so version_sync can keep the literal
# versions (e.g. kotlin_version) in sync with the SSoT.
DEFAULT_PROJECT_DEFAULTS = {
    'group': 'com.example',
    'version': '0.1.0',
    'gradle_version': DEFAULT_GRADLE_VERSION,
    'kotlin_version': '2.5.0',
    'jdk_version': '25',
}

# Security: Official public key for signed repositories
# This key is used to verify official gradleInit templates and modules
OFFICIAL_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIICIjANBgkqhkiG9w0BAQEFAAOCAg8AMIICCgKCAgEAyYmNo5C/Dv50rEuYR0n8
/uqlrYmyuKzQcdYYYth2URyzlUNQd0GFYLlGYtrV+GL8CosB/V3cze4zwz1sB/h+
uUr2tBZmrY0uWoOVUkQqhU52RBD8xpNsTWnwhdBVXD/OsTCuVncPKxCEn2UxkWpi
w7Opu2LJqtGmhLBJ8S2ASD6hFS5MllUb4Wm5Ks3U7XNaCSb2qyrvJ7gNrVDGtq4j
5k5CaG+YDeMZVM5rXgyZO6mjuH09j+XrcMsyOmdqv3RlvMmHJr1q/qKohLndQZ8K
CNfgeOpUhv+bM3gPZVG6RvNgcefRchJ2ba+abfGhZgwk10qN4dOnbesdOAPkffLY
zAq/I3TxBiuPkEdwbGpEEdqlE+3p05swNzLZbzKHV+8egJB2EFwiq9m1m7EXj1n7
9HWfJEVphjN4XOxxLXLXme7HncQMCgN0egsu6PDD0yeUgPxsECjJNCRoSA0AJ4+e
tPpyKhpAw5YqoGVm6o7ntx9h90i+rzDRmtgrQ5g9wxADkvII5TFoXAfDEX0EvxHK
HWGqSL6GT43K9RGF6ecy+PXWW+dty77z681Lx9bWK5HxqCkoC+9F3cZI+cwpIqWo
Asg2ENBVvvr+7B4TOQ+m+Q6DdPpx2MvMwPy8vm5xRm4mJ5/ftgqnZBpCsma/zeXS
iANsmikbjFw5rrY2yFiVdK0CAwEAAQ==
-----END PUBLIC KEY-----"""

# Trust levels
TRUST_OFFICIAL = "official"      # Signed with embedded key
TRUST_VERIFIED = "verified"      # Signed with user-imported key
TRUST_UNVERIFIED = "unverified"  # No signature verification

# Auto-install flag (set via --install-deps)
AUTO_INSTALL_DEPS = '--install-deps' in sys.argv


# ============================================================================
# Package Management
# ============================================================================

def install_package(package_name: str) -> bool:
    """
    Install a Python package using pip.

    Args:
        package_name: Name of the package to install

    Returns:
        True if installation succeeded
    """
    print(f"[INFO] Installing package: {package_name}")
    try:
        result = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', package_name, '--break-system-packages'],
            capture_output=True,
            text=True
        )
        if result.returncode == 0:
            print(f"[OK] Package '{package_name}' installed successfully")
            return True
        else:
            # Try without --break-system-packages (older pip)
            result = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', package_name],
                capture_output=True,
                text=True
            )
            if result.returncode == 0:
                print(f"[OK] Package '{package_name}' installed successfully")
                return True
            print(f"[ERROR] Failed to install '{package_name}': {result.stderr}")
            return False
    except Exception as e:
        print(f"[ERROR] Failed to install '{package_name}': {e}")
        return False


def prompt_install_package(package_name: str, feature_name: str) -> bool:
    """
    Prompt user to install a missing package.

    Args:
        package_name: Name of the package to install
        feature_name: Human-readable feature name that requires this package

    Returns:
        True if package is now available
    """
    # Check if already installed
    try:
        __import__(package_name.split('[')[0])  # Handle extras like package[extra]
        return True
    except ImportError:
        pass

    # Auto-install mode (CI)
    if AUTO_INSTALL_DEPS:
        return install_package(package_name)

    # Interactive prompt
    print()
    print(f"Package '{package_name}' is required for {feature_name}.")
    try:
        response = input("Install now? [Y/n]: ").strip().lower()
    except EOFError:
        response = 'n'

    if response in ['', 'y', 'yes']:
        if install_package(package_name):
            print()
            print("[INFO] Please restart gradleInit to use the new package.")
            sys.exit(0)
        else:
            return False
    else:
        print(f"[INFO] Skipped installation of '{package_name}'")
        return False


# Python package dependencies: module_name -> pip_package_name.
# PyYAML is required because TEMPLATE.md front-matter uses nested structures
# (subproject_mode, requirements, arguments) that the no-dependency fallback
# parser cannot read correctly.
REQUIRED_PACKAGES = {
    'toml': 'toml',
    'jinja2': 'jinja2',
    'yaml': 'pyyaml',
}
OPTIONAL_PACKAGES: Dict[str, str] = {}


def check_and_install_dependencies() -> bool:
    """
    Check for required dependencies and offer to install missing ones.

    Returns:
        True if all required dependencies are available
    """
    # Required packages: module_name -> pip_package_name
    # PyYAML is required: TEMPLATE.md front-matter uses nested structures
    # (subproject_mode, requirements, arguments) that only a real YAML parser
    # reads correctly.
    required = dict(REQUIRED_PACKAGES)

    # Optional packages
    optional = dict(OPTIONAL_PACKAGES)

    missing_required = []
    missing_optional = []

    # Check required
    for module_name, package_name in required.items():
        try:
            __import__(module_name)
        except ImportError:
            missing_required.append((module_name, package_name))

    # Check optional
    for module_name, package_name in optional.items():
        try:
            __import__(module_name)
        except ImportError:
            missing_optional.append((module_name, package_name))

    # Handle missing required packages
    if missing_required:
        print()
        print("=" * 60)
        print("  Missing Required Dependencies")
        print("=" * 60)
        print()

        for module_name, package_name in missing_required:
            print(f"  - {package_name}")
        print()

        if AUTO_INSTALL_DEPS:
            print("[INFO] Auto-installing required packages...")
            all_installed = True
            for module_name, package_name in missing_required:
                if not install_package(package_name):
                    all_installed = False

            if all_installed:
                print()
                print("[INFO] All packages installed. Please restart gradleInit.")
                sys.exit(0)
            else:
                print()
                print("[ERROR] Some packages failed to install.")
                sys.exit(1)
        else:
            try:
                response = input("Install required packages now? [Y/n]: ").strip().lower()
            except EOFError:
                response = 'n'

            if response in ['', 'y', 'yes']:
                all_installed = True
                for module_name, package_name in missing_required:
                    if not install_package(package_name):
                        all_installed = False

                if all_installed:
                    print()
                    print("[INFO] All packages installed. Please restart gradleInit.")
                    sys.exit(0)
                else:
                    print()
                    print("[ERROR] Some packages failed to install.")
                    print("Install manually with:")
                    for _, package_name in missing_required:
                        print(f"  pip install {package_name} --break-system-packages")
                    sys.exit(1)
            else:
                print()
                print("Install manually with:")
                for _, package_name in missing_required:
                    print(f"  pip install {package_name} --break-system-packages")
                print()
                sys.exit(1)

    # Report optional missing (no install prompt)
    if missing_optional:
        # Only show note, don't spam on every run
        pass

    return True


# Check dependencies before importing
check_and_install_dependencies()

# Now safe to import required packages
import toml
import jinja2

# Optional imports
try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


# ============================================================================
# Feature-Specific Package Checks
# ============================================================================

# Cryptography availability (checked lazily when needed)
CRYPTOGRAPHY_AVAILABLE = False
try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    from cryptography.hazmat.backends import default_backend
    from cryptography.exceptions import InvalidSignature
    CRYPTOGRAPHY_AVAILABLE = True
except ImportError:
    pass


def ensure_cryptography() -> bool:
    """
    Ensure cryptography package is available.
    Prompts for installation if missing.

    Returns:
        True if cryptography is available
    """
    global CRYPTOGRAPHY_AVAILABLE

    if CRYPTOGRAPHY_AVAILABLE:
        return True

    if prompt_install_package('cryptography', 'security features (signing, verification)'):
        # Try to import again
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa, padding
            from cryptography.hazmat.backends import default_backend
            from cryptography.exceptions import InvalidSignature
            CRYPTOGRAPHY_AVAILABLE = True
            return True
        except ImportError:
            pass

    return False


def _normalize_text_bytes(data: bytes) -> bytes:
    """Collapse CRLF/CR to LF for text content so line endings never affect a hash.

    Repository signatures hash raw file bytes and sign the CHECKSUMS bytes. Without
    this, a CRLF working copy (Windows, or a checkout with core.autocrlf) would not
    match an LF commit and verification would fail. Binary files (those containing a
    NUL byte, e.g. gradle-wrapper.jar) are returned unchanged to avoid corrupting them.
    """
    if b"\x00" in data:
        return data
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def write_text_lf(path: Path, content: str, encoding: str = 'utf-8') -> None:
    """Write text using LF line endings on every platform.

    Path.write_text() opens in text mode, so on Windows Python rewrites every
    '\\n' to '\\r\\n'. That silently turned LF files (e.g. gradle/libs.versions.toml)
    into CRLF whenever gradleInit rewrote them. Writing bytes bypasses the
    translation, so generated and updated files stay LF regardless of platform.
    """
    normalized = content.replace('\r\n', '\n').replace('\r', '\n')
    path.write_bytes(normalized.encode(encoding))


class RepositorySecurity:
    """
    Handle repository signing and verification.

    Uses RSA-4096 with SHA-256 for signatures.
    Requires 'cryptography' package for security features.
    """

    KEY_SIZE = 4096
    CHECKSUMS_FILE = "CHECKSUMS.sha256"
    SIGNATURE_FILE = "CHECKSUMS.sig"

    def __init__(self, keys_dir: Optional[Path] = None):
        """
        Initialize security manager.

        Args:
            keys_dir: Directory for storing keys. Defaults to ~/.gradleInit/keys/
        """
        if keys_dir is None:
            keys_dir = Path.home() / '.gradleInit' / 'keys'
        self.keys_dir = keys_dir

    @staticmethod
    def is_available() -> bool:
        """Check if cryptography package is available"""
        return CRYPTOGRAPHY_AVAILABLE

    @staticmethod
    def require_available() -> bool:
        """
        Ensure cryptography is available, prompt for installation if not.

        Returns:
            True if available

        Raises:
            RuntimeError if not available and user declined installation
        """
        if not ensure_cryptography():
            raise RuntimeError(
                "Security features require 'cryptography' package."
            )
        return True

    def generate_keypair(self, name: str) -> Tuple[Path, Path]:
        """
        Generate a new RSA keypair.

        Args:
            name: Name for the keypair (e.g., "company")

        Returns:
            Tuple of (private_key_path, public_key_path)
        """
        self.require_available()

        self.keys_dir.mkdir(parents=True, exist_ok=True)

        private_key_path = self.keys_dir / f"{name}.private.pem"
        public_key_path = self.keys_dir / f"{name}.public.pem"

        # Check if already exists
        if private_key_path.exists() or public_key_path.exists():
            raise FileExistsError(
                f"Key '{name}' already exists at\n{private_key_path}\n{public_key_path}"
            )

        # Generate private key
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=self.KEY_SIZE,
            backend=default_backend()
        )

        # Serialize private key
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        )

        # Serialize public key
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )

        # Write keys
        private_key_path.write_bytes(private_pem)
        public_key_path.write_bytes(public_pem)

        # Set restrictive permissions on private key (Unix only)
        if not IS_WINDOWS:
            os.chmod(private_key_path, 0o600)

        return private_key_path, public_key_path

    def import_public_key(self, name: str, key_source: str) -> Path:
        """
        Import a public key from file or URL.

        Args:
            name: Name for the key
            key_source: Path or URL to public key PEM file

        Returns:
            Path to imported key
        """
        self.require_available()

        self.keys_dir.mkdir(parents=True, exist_ok=True)

        public_key_path = self.keys_dir / f"{name}.public.pem"

        if public_key_path.exists():
            raise FileExistsError(f"Key '{name}' already exists")

        # Load key content
        if key_source.startswith('http://') or key_source.startswith('https://'):
            import urllib.request
            with urllib.request.urlopen(key_source, timeout=30) as response:
                key_pem = response.read()
        else:
            key_pem = Path(key_source).read_bytes()

        # Validate it's a valid public key
        try:
            serialization.load_pem_public_key(key_pem, backend=default_backend())
        except Exception as e:
            raise ValueError(f"Invalid public key: {e}")

        # Save key
        public_key_path.write_bytes(key_pem)

        return public_key_path

    def get_public_key(self, name: str) -> Optional[bytes]:
        """
        Get public key bytes by name.

        Args:
            name: Key name, or "official" for embedded key

        Returns:
            PEM-encoded public key bytes, or None if not found
        """
        if name == "official":
            return OFFICIAL_PUBLIC_KEY.encode('utf-8')

        key_path = self.keys_dir / f"{name}.public.pem"
        if key_path.exists():
            return key_path.read_bytes()

        return None

    def list_keys(self) -> List[Dict[str, Any]]:
        """
        List all available keys.

        Returns:
            List of dicts with key info
        """
        keys = []

        # Official key
        keys.append({
            'name': 'official',
            'type': 'embedded',
            'path': None,
            'has_private': False
        })

        # User keys
        if self.keys_dir.exists():
            for key_file in self.keys_dir.glob('*.public.pem'):
                name = key_file.stem.replace('.public', '')
                private_exists = (self.keys_dir / f"{name}.private.pem").exists()
                keys.append({
                    'name': name,
                    'type': 'imported' if not private_exists else 'generated',
                    'path': str(key_file),
                    'has_private': private_exists
                })

        return keys

    def sign_repository(self, repo_path: Path, key_name: str) -> Tuple[Path, Path]:
        """
        Sign a repository by creating checksums and signature.

        Args:
            repo_path: Path to repository root
            key_name: Name of private key to use

        Returns:
            Tuple of (checksums_path, signature_path)
        """
        self.require_available()

        # Load private key
        private_key_path = self.keys_dir / f"{key_name}.private.pem"
        if not private_key_path.exists():
            raise FileNotFoundError(f"Private key '{key_name}' not found")

        private_key = serialization.load_pem_private_key(
            private_key_path.read_bytes(),
            password=None,
            backend=default_backend()
        )

        # Generate checksums for all relevant files
        checksums_content = self._generate_checksums(repo_path)

        # Convert to bytes with explicit LF (cross-platform consistency)
        checksums_bytes = _normalize_text_bytes(checksums_content.encode('utf-8'))

        # Write checksums file (binary mode to preserve LF)
        checksums_path = repo_path / self.CHECKSUMS_FILE
        checksums_path.write_bytes(checksums_bytes)

        # Sign checksums
        signature = private_key.sign(
            checksums_bytes,
            padding.PKCS1v15(),
            hashes.SHA256()
        )

        # Write signature
        signature_path = repo_path / self.SIGNATURE_FILE
        signature_path.write_bytes(signature)

        return checksums_path, signature_path

    def verify_repository(self, repo_path: Path, key_name: str) -> Tuple[bool, str]:
        """
        Verify repository signature.

        Args:
            repo_path: Path to repository root
            key_name: Name of public key to use

        Returns:
            Tuple of (success, message)
        """
        self.require_available()

        checksums_path = repo_path / self.CHECKSUMS_FILE
        signature_path = repo_path / self.SIGNATURE_FILE

        # Check files exist
        if not checksums_path.exists():
            return False, f"Checksums file not found: {self.CHECKSUMS_FILE}"
        if not signature_path.exists():
            return False, f"Signature file not found: {self.SIGNATURE_FILE}"

        # Load public key
        public_key_pem = self.get_public_key(key_name)
        if public_key_pem is None:
            return False, f"Public key '{key_name}' not found"

        try:
            public_key = serialization.load_pem_public_key(
                public_key_pem,
                backend=default_backend()
            )
        except Exception as e:
            return False, f"Invalid public key: {e}"

        # Read checksums and signature
        checksums_content = _normalize_text_bytes(checksums_path.read_bytes())
        signature = signature_path.read_bytes()

        # Verify signature
        try:
            public_key.verify(
                signature,
                checksums_content,
                padding.PKCS1v15(),
                hashes.SHA256()
            )
        except InvalidSignature:
            return False, "Signature verification FAILED - repository may be tampered"
        except Exception as e:
            return False, f"Verification error: {e}"

        # Verify individual file checksums
        valid, message = self._verify_checksums(repo_path, checksums_content.decode('utf-8'))
        if not valid:
            return False, message

        return True, "Signature verified"

    def _get_file_hash(self, repo_path: Path, rel_path: str) -> Optional[str]:
        """Get SHA256 hash of file content (line endings normalized for text)."""
        file_path = repo_path / rel_path
        if not file_path.exists():
            return None

        data = _normalize_text_bytes(file_path.read_bytes())
        return hashlib.sha256(data).hexdigest()

    def _generate_checksums(self, repo_path: Path) -> str:
        """Generate SHA256 checksums for repository files tracked by git"""
        lines = []

        # Get list of tracked files from git
        try:
            result = subprocess.run(
                ['git', 'ls-files'],
                cwd=repo_path,
                capture_output=True,
                text=True,
                check=True
            )
            tracked_files = result.stdout.strip().split('\n')
        except (subprocess.CalledProcessError, FileNotFoundError):
            # Fallback: use all files if git not available
            tracked_files = None

        # Files to exclude from checksums
        exclude_files = {self.CHECKSUMS_FILE, self.SIGNATURE_FILE}

        if tracked_files:
            # Use git tracked files
            for rel_path_str in sorted(tracked_files):
                if not rel_path_str:
                    continue
                if rel_path_str in exclude_files:
                    continue

                file_path = repo_path / rel_path_str
                if file_path.exists() and file_path.is_file():
                    sha256 = self._get_file_hash(repo_path, rel_path_str)
                    if sha256:
                        # Use posix path for cross-platform consistency
                        lines.append(f"{sha256}  {Path(rel_path_str).as_posix()}")
        else:
            # Fallback: scan directory
            exclude_patterns = {'.git', '__pycache__'}

            for file_path in sorted(repo_path.rglob('*')):
                if file_path.is_dir():
                    continue

                rel_path = file_path.relative_to(repo_path)
                if any(part in exclude_patterns for part in rel_path.parts):
                    continue
                if any(part.startswith('.') for part in rel_path.parts):
                    continue
                if rel_path.name in exclude_files:
                    continue

                sha256 = self._get_file_hash(repo_path, rel_path.as_posix())
                if sha256:
                    lines.append(f"{sha256}  {rel_path.as_posix()}")

        return '\n'.join(lines) + '\n'

    def _verify_checksums(self, repo_path: Path, checksums_content: str) -> Tuple[bool, str]:
        """Verify individual file checksums"""
        for line in checksums_content.strip().split('\n'):
            if not line.strip():
                continue

            parts = line.split('  ', 1)
            if len(parts) != 2:
                continue

            expected_hash, rel_path = parts
            file_path = repo_path / rel_path

            if not file_path.exists():
                return False, f"Missing file: {rel_path}"

            actual_hash = self._get_file_hash(repo_path, rel_path)
            if actual_hash != expected_hash:
                return False, f"Checksum mismatch: {rel_path}"

        return True, "All checksums valid"


# ============================================================================
# Gradle Version Management
# ============================================================================

def _filter_gradle_versions(data: List[dict], include_rc: bool = False,
                            include_nightly: bool = False) -> List[str]:
    """Filter Gradle /versions/all entries by their metadata flags.

    Nightly builds carry a timestamp version (e.g. 9.7.0-20260602012325+0000) that
    does NOT contain the word 'nightly', so filtering must use the metadata fields
    (snapshot/nightly/releaseNightly/rcFor/activeRc/milestoneFor/broken), not a
    substring match on the version string.
    """
    versions = []
    for item in data:
        version = item.get('version', '')
        if not version or item.get('broken'):
            continue
        if (item.get('snapshot') or item.get('nightly') or item.get('releaseNightly')) and not include_nightly:
            continue
        if (item.get('rcFor') or item.get('activeRc')) and not include_rc:
            continue
        if item.get('milestoneFor'):
            continue
        versions.append(version)
    return versions


def fetch_gradle_versions(include_rc: bool = False, include_nightly: bool = False) -> List[str]:
    """
    Fetch available Gradle versions from services.gradle.org

    Args:
        include_rc: Include release candidates
        include_nightly: Include nightly builds

    Returns:
        List of version strings, sorted newest first
    """
    try:
        import urllib.request

        with urllib.request.urlopen(GRADLE_VERSIONS_URL, timeout=10) as response:
            data = json.loads(response.read().decode('utf-8'))

        return _filter_gradle_versions(data, include_rc=include_rc, include_nightly=include_nightly)

    except Exception as e:
        print_warning(f"Could not fetch Gradle versions: {e}")
        return []


def get_latest_gradle_version(include_rc: bool = False) -> Optional[str]:
    """
    Get the latest stable Gradle version

    Args:
        include_rc: Include release candidates

    Returns:
        Latest version string or None if fetch failed
    """
    versions = fetch_gradle_versions(include_rc=include_rc, include_nightly=False)

    # Filter for stable releases (no rc, no milestone)
    if not include_rc:
        stable_versions = [v for v in versions
                           if not any(x in v.lower() for x in ['rc', 'milestone', 'beta', 'alpha'])]
        if stable_versions:
            return stable_versions[0]

    return versions[0] if versions else None


def select_gradle_version_interactive() -> str:
    """
    Interactive Gradle version selection

    Returns:
        Selected version string
    """
    print()
    print("=" * 70)
    print("  Select Gradle Version")
    print("=" * 70)
    print()
    print("Fetching available Gradle versions...")

    versions = fetch_gradle_versions(include_rc=False, include_nightly=False)

    if not versions:
        print_warning("Could not fetch versions from gradle.org")
        print_info(f"Using default: {DEFAULT_GRADLE_VERSION}")
        return DEFAULT_GRADLE_VERSION

    # Show top 15 versions
    print()
    print("Available versions (showing latest 15 stable releases):")
    print()

    display_versions = versions[:15]
    for i, version in enumerate(display_versions, 1):
        marker = " (latest)" if i == 1 else ""
        print(f"  {i:2}. {version}{marker}")

    print()
    print(f"  0. Use default ({DEFAULT_GRADLE_VERSION})")
    print()

    while True:
        try:
            choice = input("Enter number (0-15) or version string: ").strip()

            # Direct version string
            if '.' in choice:
                return choice

            # Number selection
            num = int(choice)
            if num == 0:
                return DEFAULT_GRADLE_VERSION
            if 1 <= num <= len(display_versions):
                return display_versions[num - 1]

            print_error(f"Invalid selection. Please enter 0-{len(display_versions)}")

        except ValueError:
            print_error("Invalid input. Enter a number or version string")
        except KeyboardInterrupt:
            print()
            print_info(f"Using default: {DEFAULT_GRADLE_VERSION}")
            return DEFAULT_GRADLE_VERSION


# ============================================================================
# Verbose Command Execution
# ============================================================================

def run_command(cmd: list, cwd: Path = None, check: bool = True,
                capture_output: bool = True, verbose: bool = True) -> subprocess.CompletedProcess:
    """
    Run command with optional verbose output.

    Args:
        cmd: Command as list of strings
        cwd: Working directory
        check: Raise on non-zero exit
        capture_output: Capture stdout/stderr
        verbose: Show command being executed

    Returns:
        CompletedProcess result
    """
    if verbose:
        print_info(f"Executing: {' '.join(cmd)}")
        if cwd:
            print_info(f"Working directory: {cwd}")

    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        check=check,
        capture_output=capture_output,
        text=True
    )


# ============================================================================
# Scoop Shims Support
# ============================================================================

def get_scoop_shim_paths() -> Tuple[Optional[Path], Optional[Path]]:
    """Get paths to Scoop shim files if Scoop is available"""
    if not SCOOP_SHIMS_DIR:
        return None, None

    shims_dir = Path(SCOOP_SHIMS_DIR)
    if not shims_dir.exists():
        return None, None

    cmd_shim = shims_dir / 'gradleInit.cmd'
    sh_shim = shims_dir / 'gradleInit'

    return cmd_shim, sh_shim


def are_scoop_shims_installed() -> bool:
    """Check if Scoop shims are installed"""
    cmd_shim, sh_shim = get_scoop_shim_paths()
    if not cmd_shim or not sh_shim:
        return False
    return cmd_shim.exists() and sh_shim.exists()


def install_scoop_shims() -> bool:
    """Install Scoop shims for gradleInit"""
    if not SCOOP_SHIMS_DIR:
        print_error("SCOOP environment variable not set")
        print_info("Scoop is not installed or not configured")
        return False

    shims_dir = Path(SCOOP_SHIMS_DIR)
    if not shims_dir.exists():
        print_error(f"Scoop shims directory not found: {shims_dir}")
        return False

    # Get current script path
    script_path = Path(__file__).resolve()

    # Convert to Unix-style path for Git Bash compatibility
    script_path_unix = str(script_path).replace('\\', '/')
    if script_path_unix[1] == ':':
        # C:\path\to\file -> /c/path/to/file
        script_path_unix = '/' + script_path_unix[0].lower() + script_path_unix[2:]

    # Windows CMD shim
    cmd_shim = shims_dir / 'gradleInit.cmd'
    cmd_content = f"""@echo off
REM Scoop shim for gradleInit
REM Auto-generated by gradleInit.py --scoop-shims-install
REM Forwards all arguments to the Python script

python3 "{script_path}" %*
"""

    # Unix shell shim (for Git Bash, MSYS2, etc.)
    sh_shim = shims_dir / 'gradleInit'
    sh_content = f"""#!/bin/sh
# Scoop shim for gradleInit
# Auto-generated by gradleInit.py --scoop-shims-install
# Forwards all arguments to the Python script

python3 {script_path_unix} "$@"
"""

    try:
        # Write CMD shim
        print_info(f"Creating: {cmd_shim}")
        # Windows batch files are CRLF by convention; write it explicitly so the
        # result does not depend on the platform running gradleInit.
        cmd_shim.write_bytes(cmd_content.replace('\r\n', '\n').replace('\n', '\r\n').encode('utf-8'))

        # Write shell shim
        print_info(f"Creating: {sh_shim}")
        write_text_lf(sh_shim, sh_content)

        # Make shell shim executable (doesn't hurt on Windows)
        try:
            os.chmod(sh_shim, 0o755)
        except Exception:
            pass  # Ignore on Windows

        print_success("Scoop shims installed successfully!")
        print()
        print_info("You can now run gradleInit from anywhere:")
        print("  gradleInit init my-project --template kotlin-single")
        print()
        print_info("To uninstall shims:")
        print("  gradleInit --scoop-shims-uninstall")

        return True

    except Exception as e:
        print_error(f"Failed to install Scoop shims: {e}")
        return False


def uninstall_scoop_shims() -> bool:
    """Uninstall Scoop shims for gradleInit"""
    cmd_shim, sh_shim = get_scoop_shim_paths()

    if not cmd_shim or not sh_shim:
        print_error("SCOOP environment variable not set")
        return False

    if not cmd_shim.exists() and not sh_shim.exists():
        print_warning("Scoop shims are not installed")
        return True

    try:
        removed = []

        if cmd_shim.exists():
            print_info(f"Removing: {cmd_shim}")
            cmd_shim.unlink()
            removed.append('gradleInit.cmd')

        if sh_shim.exists():
            print_info(f"Removing: {sh_shim}")
            sh_shim.unlink()
            removed.append('gradleInit')

        if removed:
            print_success(f"Scoop shims uninstalled: {', '.join(removed)}")

        return True

    except Exception as e:
        print_error(f"Failed to uninstall Scoop shims: {e}")
        return False


# ============================================================================
# Git Availability Check
# ============================================================================

def check_git_available() -> bool:
    """Check if git is installed"""
    try:
        subprocess.run(['git', '--version'],
                       capture_output=True,
                       check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


GIT_AVAILABLE = check_git_available()


# ============================================================================
# Utility Functions
# ============================================================================

def print_header(message: str):
    """Print header message"""
    print(f"\n{'=' * 70}")
    print(f"  {message}")
    print(f"{'=' * 70}\n")


def print_success(message: str):
    """Print success message"""
    print(f"[OK] {message}")


def print_error(message: str):
    """Print error message"""
    print(f"[ERROR] {message}", file=sys.stderr)


def print_info(message: str):
    """Print info message"""
    print(f"-> {message}")


def print_warning(message: str):
    """Print warning message"""
    print(f"[WARN] {message}")


def parse_github_url(url: str) -> Optional[Tuple[str, Optional[str]]]:
    """
    Parse GitHub URL and extract clone URL and subdirectory.

    Supports formats:
    - https://github.com/user/repo
    - https://github.com/user/repo.git
    - https://github.com/user/repo/tree/branch/subdir
    - github.com/user/repo/tree/branch/path/to/template

    Args:
        url: GitHub URL

    Returns:
        Tuple of (clone_url, subdir_path) or None if not a GitHub URL

    Examples:
        >>> parse_github_url("https://github.com/stotz/gradleInitTemplates/tree/main/kotlin-single")
        ('https://github.com/stotz/gradleInitTemplates.git', 'kotlin-single')

        >>> parse_github_url("https://github.com/stotz/gradleInitTemplates")
        ('https://github.com/stotz/gradleInitTemplates.git', None)
    """
    # Pattern: github.com/user/repo(/tree/branch/subdir)?
    pattern = r'(?:https?://)?github\.com/([^/]+)/([^/]+?)(?:\.git)?(?:/tree/[^/]+/(.+))?/?$'
    match = re.match(pattern, url)

    if not match:
        return None

    user, repo, subdir = match.groups()
    clone_url = f"https://github.com/{user}/{repo}.git"

    return (clone_url, subdir if subdir else None)


# ============================================================================
# Configuration Paths
# ============================================================================

class GradleInitPaths:
    """Manage ~/.gradleInit/ directory structure"""

    def __init__(self, base_dir: Optional[Path] = None):
        # Ensure base_dir is always a Path object
        if base_dir:
            self.base_dir = Path(base_dir) if not isinstance(base_dir, Path) else base_dir
        else:
            # Respect HOME environment variable for testing
            import os
            home = os.environ.get('HOME')
            if home:
                self.base_dir = Path(home) / '.gradleInit'
            else:
                self.base_dir = Path.home() / '.gradleInit'

        # Subdirectories
        self.config_file = self.base_dir / 'config'
        self.templates_dir = self.base_dir / 'templates'
        self.modules_dir = self.base_dir / 'modules'
        self.cache_dir = self.base_dir / 'cache'

        # Template repositories
        self.official_templates = self.templates_dir / 'official'
        self.custom_templates = self.templates_dir / 'custom'

        # Cache subdirectories
        self.remote_cache = self.cache_dir / 'remote'
        self.compiled_templates = self.cache_dir / 'compiled'

    def ensure_structure(self):
        """Create directory structure if it doesn't exist"""
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.templates_dir.mkdir(exist_ok=True)
        self.official_templates.mkdir(exist_ok=True)  # Create official templates dir
        self.cache_dir.mkdir(exist_ok=True)
        self.remote_cache.mkdir(exist_ok=True)
        self.compiled_templates.mkdir(exist_ok=True)
        self.custom_templates.mkdir(exist_ok=True)

        # Rebuild the compiled cache when the tool version changed. mtime-based
        # validity cannot detect changes to the compilation logic itself, so a
        # cache written by an older gradleInit is cleared on first run of a new
        # version.
        self._invalidate_stale_cache()

        # Create default config if not exists
        if not self.config_file.exists():
            self._create_default_config()

    def _invalidate_stale_cache(self):
        """Clear the compiled template cache if gradleInit's version changed."""
        self.cache_rebuilt = False
        marker = self.cache_dir / '.tool_version'
        try:
            previous = marker.read_text(encoding='utf-8').strip() if marker.exists() else None
        except OSError:
            previous = None
        if previous == SCRIPT_VERSION:
            return
        if self.compiled_templates.exists():
            for child in self.compiled_templates.iterdir():
                try:
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink()
                except OSError:
                    pass
        try:
            write_text_lf(marker, SCRIPT_VERSION)
        except OSError:
            pass
        # Only report a rebuild for an actual version change, not first run.
        self.cache_rebuilt = previous is not None

    def _create_default_config(self):
        """Create default config file"""
        default_config = {
            'templates': {
                'official_repo': TEMPLATES_REPO,
                'auto_update': False,
                'update_interval': 'weekly'
            },
            'modules': {
                'repo': MODULES_REPO,
                'auto_load': True,
                'version': MODULES_VERSION
            },
            'defaults': dict(DEFAULT_PROJECT_DEFAULTS),
            'versions': {
                'maven_recent_hours': 48
            },
            'custom': {
                'author': '',
                'email': '',
                'company': '',
                'license': 'MIT'
            }
        }

        write_text_lf(self.config_file, toml.dumps(default_config))
        print_success(f"Created default config: {self.config_file}")


# ============================================================================
# Module Loader (Optional Modules)
# ============================================================================

class ModuleLoader:
    """
    Load optional modules from ~/.gradleInit/modules/

    Features enabled by modules:
    - Maven Central integration
    - Spring Boot BOM support
    - Advanced update manager
    """

    def __init__(self, paths: GradleInitPaths):
        self.paths = paths
        self.modules_dir = paths.modules_dir

        # Feature flags
        self.maven_central_available = False
        self.spring_boot_available = False
        self.updater_available = False

    def ensure_modules(self, auto_download: bool = True) -> bool:
        """
        Ensure modules are available

        Args:
            auto_download: If True, offer to download modules on first run

        Returns:
            True if modules loaded, False if not available
        """
        # Check if modules already exist
        if self._modules_exist():
            return self._load_modules()

        # Modules don't exist
        if not auto_download:
            return False

        # Check git availability
        if not GIT_AVAILABLE:
            print_warning("Git not available - advanced features disabled")
            print_info("Install git to enable Maven Central, Spring Boot BOM")
            return False

        # First run - offer to download modules
        # Guard against non-interactive environments (CI, piped input)
        if not sys.stdin.isatty():
            print_info("Non-interactive mode detected - skipping module prompt")
            print_info("Run: gradleInit modules --download")
            return False

        self._show_modules_prompt()

        try:
            response = input("Download optional modules? [Y/n]: ").strip().lower()
        except EOFError:
            # stdin is not a terminal after all: on Windows isatty() is True
            # for the NUL device, so a subprocess with stdin=DEVNULL gets here
            # and input() raises. Treat it like a declined prompt.
            print()
            print_info("No input available - skipping module download")
            print_info("Run: gradleInit modules --download")
            return False

        if response in ['', 'y', 'yes', 'j', 'ja']:
            return self._download_modules()

        print_info("Continuing without advanced features")
        print_info("You can download later: gradleInit modules --download")
        return False

    def _show_modules_prompt(self):
        """Show user-friendly prompt for module download"""
        print()
        print("+-------------------------------------------------+")
        print("| Optional Advanced Features Available            |")
        print("+-------------------------------------------------+")
        print("| * Maven Central integration                     |")
        print("| * Spring Boot BOM support                       |")
        print("| * Advanced dependency updates                   |")
        print("|                                                 |")
        print("| Size: ~50 KB (one-time download)                |")
        print("+-------------------------------------------------+")
        print()

    def _modules_exist(self) -> bool:
        """Check if modules directory exists and is valid"""
        return (
                self.modules_dir.exists() and
                (self.modules_dir / '.git').exists() and
                (self.modules_dir / 'resolvers').exists()
        )

    def _download_modules(self) -> bool:
        """Download modules from GitHub"""
        print_info(f"Downloading modules from {MODULES_REPO}...")

        try:
            # Create parent directory
            self.modules_dir.parent.mkdir(parents=True, exist_ok=True)

            # Check if directory exists but is not a valid git repo
            if self.modules_dir.exists():
                git_dir = self.modules_dir / '.git'
                if not git_dir.exists():
                    print_error(f"Directory exists but is not a Git repository:")
                    print_error(f"  {self.modules_dir}")
                    print()
                    print_info("To fix this, remove the directory and try again:")
                    print_info(f"  rm -rf \"{self.modules_dir}\"")
                    print_info("  gradleInit modules --download")
                    print()
                    print_warning("Continuing without advanced features")
                    return False

            # Clone repository
            cmd = ['git', 'clone', '--depth', '1']

            # Pin to specific version if not "main"
            if MODULES_VERSION != "main":
                cmd.extend(['--branch', MODULES_VERSION])

            cmd.extend([MODULES_REPO, str(self.modules_dir)])

            result = subprocess.run(cmd, capture_output=True, text=True)

            if result.returncode != 0:
                # Check for common error: directory already exists
                if 'already exists' in result.stderr:
                    print_error(f"Directory already exists and is not empty:")
                    print_error(f"  {self.modules_dir}")
                    print()
                    print_info("To fix this, remove the directory and try again:")
                    print_info(f"  rm -rf \"{self.modules_dir}\"")
                    print_info("  gradleInit modules --download")
                else:
                    print_error(f"Failed to download modules: {result.stderr.strip()}")
                print()
                print_warning("Continuing without advanced features")
                return False

            print_success("Modules downloaded successfully")
            return self._load_modules()

        except Exception as e:
            print_error(f"Error downloading modules: {e}")
            print_warning("Continuing without advanced features")
            return False

    def force_download_modules(self) -> bool:
        """
        Force download modules without interactive prompt.
        Used by 'modules --download' command for CI/automation.
        """
        # Check if modules already exist
        if self._modules_exist():
            print_info("Modules already installed")
            return self._load_modules()

        # Check git availability
        if not GIT_AVAILABLE:
            print_error("Git not available - cannot download modules")
            return False

        # Download directly without asking
        return self._download_modules()

    def _load_modules(self) -> bool:
        """Load modules into Python path"""
        try:
            # Add modules directory to Python path
            if str(self.modules_dir) not in sys.path:
                sys.path.insert(0, str(self.modules_dir))

            # Try loading each module
            features_enabled = []

            # Maven Central
            try:
                import resolvers.maven_central
                self.maven_central_available = True
                features_enabled.append("Maven Central")
            except ImportError:
                pass

            # Spring Boot BOM
            try:
                import resolvers.spring_boot
                self.spring_boot_available = True
                features_enabled.append("Spring Boot BOM")
            except ImportError:
                pass

            # Update Manager
            try:
                import resolvers.updater
                self.updater_available = True
                features_enabled.append("Update Manager")
            except ImportError:
                pass

            if features_enabled:
                print_success(f"Advanced features enabled: {', '.join(features_enabled)}")

            return True

        except Exception as e:
            print_warning(f"Could not load modules: {e}")
            return False

    def update_modules(self) -> bool:
        """Update modules via git pull"""
        if not self._modules_exist():
            print_error("Modules not installed")
            print_info("Run: gradleInit modules --download")
            return False

        print_info("Updating modules...")

        try:
            result = subprocess.run(
                ['git', '-C', str(self.modules_dir), 'pull'],
                capture_output=True,
                text=True,
                check=True
            )

            # Clear Maven cache after module update
            # (resolver logic may have changed)
            self._clear_maven_cache()

            print_success("Modules updated")
            return True

        except subprocess.CalledProcessError as e:
            print_error(f"Failed to update modules: {e.stderr}")
            return False

    def _clear_maven_cache(self):
        """Clear Maven version cache"""
        cache_dir = self.paths.cache_dir / 'maven'
        if cache_dir.exists():
            try:
                import shutil
                shutil.rmtree(cache_dir)
                print_info("Maven cache cleared")
            except OSError as e:
                print_warning(f"Could not clear Maven cache: {e}")

    def get_modules_info(self) -> Dict[str, Any]:
        """Get information about installed modules"""
        if not self._modules_exist():
            return {'installed': False}

        info = {
            'installed': True,
            'path': str(self.modules_dir),
            'maven_central': self.maven_central_available,
            'spring_boot': self.spring_boot_available,
            'updater': self.updater_available
        }

        try:
            # Get current commit
            result = subprocess.run(
                ['git', '-C', str(self.modules_dir), 'rev-parse', '--short', 'HEAD'],
                capture_output=True,
                text=True,
                check=True
            )
            info['commit'] = result.stdout.strip()

            # Get version
            result = subprocess.run(
                ['git', '-C', str(self.modules_dir), 'describe', '--tags', '--always'],
                capture_output=True,
                text=True,
                check=True
            )
            info['version'] = result.stdout.strip()

        except subprocess.CalledProcessError:
            pass

        return info


# ============================================================================
# Version Management (npm-style constraints)
# ============================================================================

@dataclass
class VersionEntry:
    """Parsed version entry from libs.versions.toml"""
    name: str                        # Version key (e.g., "kotlin")
    current_version: str             # Current version value
    url: Optional[str] = None        # Maven repository URL
    constraint: Optional[str] = None # Version constraint (@pin, @*, @^1.2, etc.)
    line_number: int = 0             # Line number in file
    comment_line_number: int = 0     # Line number of comment


class VersionConstraintChecker:
    """Check versions against npm-style constraints"""

    @staticmethod
    def parse_constraint(constraint: str) -> Tuple[str, Optional[str]]:
        """
        Parse constraint string into type and value.

        Returns: (type, value) where type is one of:
            'pin', 'latest', 'caret', 'tilde', 'gte', 'lte', 'gt', 'lt', 'range', 'wildcard', 'exact'
        """
        if not constraint:
            return ('latest', None)

        constraint = constraint.strip()

        if constraint == 'pin':
            return ('pin', None)
        if constraint == '*':
            return ('latest', None)
        if constraint.startswith('^'):
            return ('caret', constraint[1:])
        if constraint.startswith('~'):
            return ('tilde', constraint[1:])
        if constraint.startswith('>=') and '<' in constraint:
            # Range: >=1.0 <2.0
            return ('range', constraint)
        if constraint.startswith('>='):
            return ('gte', constraint[2:].strip())
        if constraint.startswith('<='):
            return ('lte', constraint[2:].strip())
        if constraint.startswith('>'):
            return ('gt', constraint[1:].strip())
        if constraint.startswith('<'):
            return ('lt', constraint[1:].strip())
        if constraint.endswith('.x') or constraint.endswith('.*'):
            return ('wildcard', constraint[:-2])

        # Check if it looks like a version number (exact pin)
        import re
        if re.match(r'^\d+(\.\d+)*(-[\w.]+)?$', constraint):
            return ('exact', constraint)

        # Unknown constraint
        return ('unknown', constraint)

    @staticmethod
    def parse_version(version: str) -> Tuple[int, int, int, str]:
        """Parse version string into (major, minor, patch, rest)"""
        import re
        match = re.match(r'^(\d+)(?:\.(\d+))?(?:\.(\d+))?(.*)$', version)
        if not match:
            return (0, 0, 0, version)
        major = int(match.group(1))
        minor = int(match.group(2)) if match.group(2) else 0
        patch = int(match.group(3)) if match.group(3) else 0
        rest = match.group(4) or ''
        return (major, minor, patch, rest)

    @staticmethod
    def compare_versions(v1: str, v2: str) -> int:
        """Compare two versions. Returns -1 if v1<v2, 0 if equal, 1 if v1>v2"""
        p1 = VersionConstraintChecker.parse_version(v1)
        p2 = VersionConstraintChecker.parse_version(v2)

        for i in range(3):
            if p1[i] < p2[i]:
                return -1
            if p1[i] > p2[i]:
                return 1
        return 0

    @staticmethod
    def anchor(constraint: Optional[str], current: str) -> Optional[str]:
        """Anchor a bare caret/tilde to the current version.

        '^' and '~' carry no base version; on their own they cannot match anything.
        In that case the current version is the implied base (e.g. '^' -> '^9.4.1').
        """
        if constraint == '^':
            return '^' + current
        if constraint == '~':
            return '~' + current
        return constraint

    @staticmethod
    def is_stable(version: str) -> bool:
        """True if a version has no pre-release qualifier.

        Rejects milestones, release candidates, alpha/beta, snapshots, etc.
        (e.g. 4.1.0-M4, 7.0.0-RC1, 1.0-beta, 3.0-SNAPSHOT). A stable maintenance
        bump must never pick a pre-release.
        """
        if not version:
            return False
        return not re.search(
            r'(?i)[-_.](m\d+|rc\d*|alpha\d*|beta\d*|snapshot|milestone\d*|pre\d*|dev\d*|ea\d*|cr\d+)\b',
            version)

    @staticmethod
    def satisfies(version: str, constraint: str) -> bool:
        """Check if version satisfies the constraint"""
        ctype, cvalue = VersionConstraintChecker.parse_constraint(constraint)

        if ctype == 'pin':
            return False  # Never update
        if ctype == 'latest':
            return True   # Always update
        if ctype == 'exact':
            return False  # Pinned to exact version

        v_major, v_minor, v_patch, _ = VersionConstraintChecker.parse_version(version)

        if ctype == 'caret':
            # ^1.2.3 means >=1.2.3 <2.0.0
            c_major, c_minor, c_patch, _ = VersionConstraintChecker.parse_version(cvalue)
            if v_major != c_major:
                return False
            if v_major == 0:
                # Special case: ^0.x allows only patch updates
                return v_minor == c_minor and v_patch >= c_patch
            return VersionConstraintChecker.compare_versions(version, cvalue) >= 0

        if ctype == 'tilde':
            # ~1.2.3 means >=1.2.3 <1.3.0
            c_major, c_minor, c_patch, _ = VersionConstraintChecker.parse_version(cvalue)
            if v_major != c_major or v_minor != c_minor:
                return False
            return v_patch >= c_patch

        if ctype == 'gte':
            return VersionConstraintChecker.compare_versions(version, cvalue) >= 0

        if ctype == 'lte':
            return VersionConstraintChecker.compare_versions(version, cvalue) <= 0

        if ctype == 'gt':
            return VersionConstraintChecker.compare_versions(version, cvalue) > 0

        if ctype == 'lt':
            return VersionConstraintChecker.compare_versions(version, cvalue) < 0

        if ctype == 'range':
            # Parse >=1.0 <2.0
            import re
            match = re.match(r'>=([^\s<]+)\s*<([^\s]+)', cvalue if cvalue else constraint)
            if match:
                lower = match.group(1)
                upper = match.group(2)
                return (VersionConstraintChecker.compare_versions(version, lower) >= 0 and
                        VersionConstraintChecker.compare_versions(version, upper) < 0)
            return False

        if ctype == 'wildcard':
            # 1.x means >=1.0.0 <2.0.0
            c_major, c_minor, _, _ = VersionConstraintChecker.parse_version(cvalue)
            if '.' in cvalue:
                # 1.2.x
                return v_major == c_major and v_minor == c_minor
            else:
                # 1.x
                return v_major == c_major

        return False


class VersionManager:
    """Manage dependency versions in libs.versions.toml"""

    URL_PATTERN = re.compile(
        r'#\s*(https://(?:mvnrepository\.com/artifact|plugins\.gradle\.org/plugin)/[^\s]+)'
        r'(?:\s+@(\S+))?')
    VERSION_PATTERN = re.compile(r'^(\w[\w\-_]*)\s*=\s*"([^"]+)"')

    def __init__(self, toml_path: Path):
        self.toml_path = toml_path
        self.entries: List[VersionEntry] = []
        self._parse()

    def _parse(self):
        """Parse libs.versions.toml file"""
        if not self.toml_path.exists():
            return

        content = self.toml_path.read_text(encoding='utf-8')
        lines = content.split('\n')

        in_versions_section = False
        pending_url = None
        pending_constraint = None
        pending_comment_line = 0

        for i, line in enumerate(lines, 1):
            stripped = line.strip()

            # Track sections
            if stripped.startswith('[versions]'):
                in_versions_section = True
                continue
            elif stripped.startswith('[') and stripped.endswith(']'):
                in_versions_section = False
                continue

            if not in_versions_section:
                continue

            # Check for URL comment
            url_match = self.URL_PATTERN.search(line)
            if url_match:
                pending_url = url_match.group(1)
                pending_constraint = url_match.group(2)  # May be None
                pending_comment_line = i
                continue

            # Check for version entry
            version_match = self.VERSION_PATTERN.match(stripped)
            if version_match:
                name = version_match.group(1)
                version = version_match.group(2)

                entry = VersionEntry(
                    name=name,
                    current_version=version,
                    url=pending_url,
                    constraint=pending_constraint,
                    line_number=i,
                    comment_line_number=pending_comment_line if pending_url else 0
                )
                self.entries.append(entry)

                # Reset pending
                pending_url = None
                pending_constraint = None
                pending_comment_line = 0

    def get_entry(self, name: str) -> Optional[VersionEntry]:
        """Get entry by name"""
        for entry in self.entries:
            if entry.name == name:
                return entry
        return None

    def extract_artifact_coords(self, url: str) -> Tuple[str, str]:
        """Extract groupId and artifactId from a Maven or Plugin Portal URL"""
        import re
        # https://plugins.gradle.org/plugin/org.cyclonedx.bom -> plugin marker
        match = re.search(r'plugins\.gradle\.org/plugin/([^/\s@]+)', url)
        if match:
            plugin_id = match.group(1)
            return (plugin_id, f'{plugin_id}.gradle.plugin')
        # https://mvnrepository.com/artifact/org.jetbrains.kotlin/kotlin-stdlib
        match = re.search(r'/artifact/([^/]+)/([^/\s@]+)', url)
        if match:
            return (match.group(1), match.group(2))
        return ('', '')

    def update_source_url(self, name: str, new_url: str) -> bool:
        """Rewrite the source URL in an entry's comment line, keeping the
        policy token. Used by 'versions --audit-sources --fix' to point an
        entry at the authoritative registry."""
        entry = self.get_entry(name)
        if not entry or not entry.url or not entry.comment_line_number:
            return False
        lines = self.toml_path.read_text(encoding='utf-8').split('\n')
        idx = entry.comment_line_number - 1
        if idx >= len(lines) or entry.url not in lines[idx]:
            return False
        lines[idx] = lines[idx].replace(entry.url, new_url, 1)
        write_text_lf(self.toml_path, '\n'.join(lines))
        entry.url = new_url
        return True

    def check_updates(self, maven_central=None, include_recent: bool = False, recent_hours: int = 48, force_latest: bool = False, plugin_portal=None) -> List[Dict[str, Any]]:
        """
        Check for available updates.

        Returns list of dicts with keys:
            name, current, latest, status, constraint, message
        """
        results = []

        for entry in self.entries:
            result = {
                'name': entry.name,
                'current': entry.current_version,
                'latest': None,
                'status': 'SKIP',
                'constraint': entry.constraint,
                'message': '',
                'age_hours': None
            }

            # Templated placeholder value (e.g. "{{ kotlin_version }}" or a JDK
            # hint). These are driven by gradleInit's own defaults, not by Maven
            # Central, so they must never be rewritten to a literal.
            if '{{' in entry.current_version:
                result['status'] = 'TEMPLATED'
                result['message'] = 'templated value (managed by gradleInit defaults)'
                results.append(result)
                continue

            # No URL = skip
            if not entry.url:
                result['status'] = 'SKIP'
                result['message'] = 'no source URL'
                results.append(result)
                continue

            # --latest forces every URL-backed, literal entry to track the newest
            # release, overriding @pin / implicit-pin. Used to refresh the
            # template catalogs to current versions.
            constraint = '*' if force_latest else entry.constraint

            # Pinned (unless --latest overrides)
            if not force_latest and (constraint == 'pin' or constraint is None):
                # URL without @constraint = implicitly pinned
                if constraint == 'pin':
                    result['status'] = 'PINNED'
                    result['message'] = '@pin'
                else:
                    result['status'] = 'PINNED'
                    result['message'] = 'implicit pin (no @constraint)'
                results.append(result)
                continue

            # Anchor a bare caret/tilde (e.g. '@^', as used by the SSoT) to the
            # current version before evaluating the constraint.
            effective_constraint = VersionConstraintChecker.anchor(constraint, entry.current_version)
            ctype, cvalue = VersionConstraintChecker.parse_constraint(effective_constraint)

            if ctype == 'unknown':
                result['status'] = 'UNKNOWN'
                result['message'] = f'invalid constraint @{constraint}'
                results.append(result)
                continue

            if ctype == 'exact':
                result['status'] = 'PINNED'
                result['message'] = f'@{constraint}'
                results.append(result)
                continue

            # Choose the resolver for this entry: Plugin-Portal URLs resolve
            # against the Portal's Maven repository (plugins.gradle.org/m2),
            # everything else against Maven Central. Some plugins publish
            # current releases only to the Portal while Maven Central carries
            # stale mirrors (e.g. org.cyclonedx.bom: 1.4.0 there, current on
            # the Portal).
            _is_portal = 'plugins.gradle.org' in (entry.url or '')
            resolver = plugin_portal if _is_portal else maven_central
            _source = 'Gradle Plugin Portal' if _is_portal else 'Maven Central'
            if _is_portal and resolver is None and maven_central is not None:
                result['status'] = 'SKIP'
                result['message'] = ('Gradle Plugin Portal resolver not available - '
                                     'run: gradleInit modules --update')
                results.append(result)
                continue

            # Try to get best matching version
            if resolver:
                group_id, artifact_id = self.extract_artifact_coords(entry.url)
                if group_id and artifact_id:
                    try:
                        # First check if artifact exists at all
                        all_versions = resolver.get_versions(group_id, artifact_id, limit=1, include_prerelease=True)

                        if not all_versions:
                            # Artifact not found at the configured source. For
                            # Gradle plugin markers, cross-check the Plugin
                            # Portal: many plugins are published only there.
                            _hint = ''
                            if (not _is_portal and plugin_portal is not None
                                    and artifact_id.endswith('.gradle.plugin')):
                                try:
                                    _pl = plugin_portal.get_latest_version(group_id, artifact_id)
                                except Exception:
                                    _pl = None
                                if _pl:
                                    _hint = (f'; found on Gradle Plugin Portal (latest {_pl}) - '
                                             f'switch the URL to https://plugins.gradle.org/plugin/{group_id}')
                            result['status'] = 'NOT_FOUND'
                            result['message'] = f'not on {_source} - check manually: {entry.url}{_hint}'
                            results.append(result)
                            continue

                        # For @* (latest), get latest stable version with age info
                        if ctype == 'latest':
                            version_info = resolver.get_version_info(group_id, artifact_id)
                            if version_info:
                                latest = version_info.get('version')
                                result['age_hours'] = version_info.get('age_hours')
                            else:
                                latest = resolver.get_latest_version(group_id, artifact_id)
                        else:
                            # For constraints, find best matching version
                            latest = resolver.get_matching_version(
                                group_id, artifact_id,
                                ctype, cvalue,
                                entry.current_version
                            )

                        result['latest'] = latest

                        if latest is None:
                            result['status'] = 'VIOLATE'
                            result['message'] = f'no version satisfies @{constraint}'
                        elif VersionConstraintChecker.compare_versions(latest, entry.current_version) < 0:
                            # The source's newest release is older than what we
                            # already have - impossible for an authoritative,
                            # maintained registry. The project is most likely
                            # published elsewhere (stale mirror).
                            _hint = ''
                            if (not _is_portal and plugin_portal is not None
                                    and artifact_id.endswith('.gradle.plugin')):
                                try:
                                    _pl = plugin_portal.get_latest_version(group_id, artifact_id)
                                except Exception:
                                    _pl = None
                                if _pl and VersionConstraintChecker.compare_versions(_pl, entry.current_version) >= 0:
                                    _hint = (f'; Gradle Plugin Portal has {_pl} - switch the URL to '
                                             f'https://plugins.gradle.org/plugin/{group_id}')
                            result['status'] = 'STALE_SOURCE'
                            result['message'] = (f'{_source} lists {latest} as newest, OLDER than '
                                                 f'current {entry.current_version} - the registry '
                                                 f'looks like a stale mirror; find the maintained '
                                                 f'source{_hint}')
                        elif latest == entry.current_version:
                            result['status'] = 'CURRENT'
                            result['message'] = 'up to date'
                        elif not VersionConstraintChecker.is_stable(latest):
                            # Never raise to a pre-release (milestone/RC/alpha/...)
                            result['status'] = 'CURRENT'
                            result['message'] = (f'newest match {latest} is a pre-release; '
                                                 f'staying on {entry.current_version}')
                        elif ctype == 'latest' or VersionConstraintChecker.satisfies(latest, effective_constraint):
                            # Check age if not include_recent
                            age_hours = result.get('age_hours')
                            if not include_recent and age_hours is not None and age_hours < recent_hours:
                                result['status'] = 'TOO_RECENT'
                                result['message'] = f'released {age_hours:.0f}h ago - use --include-recent'
                            else:
                                result['status'] = 'UPDATE'
                                result['message'] = f'@{constraint}'
                        else:
                            result['status'] = 'VIOLATE'
                            result['message'] = f'{latest} violates @{constraint}'
                    except Exception as e:
                        result['status'] = 'ERROR'
                        result['message'] = str(e)
            else:
                result['status'] = 'NO_API'
                result['message'] = 'Maven Central API not available'

            results.append(result)

        return results

    def update_version(self, name: str, new_version: str) -> bool:
        """Update a version in the TOML file"""
        entry = self.get_entry(name)
        if not entry:
            return False

        content = self.toml_path.read_text(encoding='utf-8')
        lines = content.split('\n')

        # Update the line
        line_idx = entry.line_number - 1
        old_line = lines[line_idx]
        new_line = re.sub(
            r'^(\s*' + re.escape(name) + r'\s*=\s*")[^"]+(")',
            r'\g<1>' + new_version + r'\g<2>',
            old_line
        )
        lines[line_idx] = new_line

        # Write back
        write_text_lf(self.toml_path, '\n'.join(lines))

        # Update entry
        entry.current_version = new_version

        return True


# ============================================================================
# Feature Stubs (When Modules Not Available)
# ============================================================================

class MavenCentralStub:
    """Stub when Maven Central module not available"""

    def __init__(self):
        self._show_message()

    def _show_message(self):
        print()
        print("+------------------------------------------+")
        print("| Maven Central Integration Not Available |")
        print("+------------------------------------------+")
        print("| To enable:                               |")
        print("|   gradleInit modules --download       |")
        print("+------------------------------------------+")
        print()


class SpringBootBOMStub:
    """Stub when Spring Boot BOM module not available"""

    def __init__(self):
        self._show_message()

    def _show_message(self):
        print()
        print("+------------------------------------------+")
        print("| Spring Boot BOM Support Not Available   |")
        print("+------------------------------------------+")
        print("| To enable:                               |")
        print("|   gradleInit modules --download       |")
        print("+------------------------------------------+")
        print()


# ============================================================================
# Template Repository (Git-based)
# ============================================================================

class TemplateRepository:
    """Manage a template repository (Git-based)"""

    def __init__(self, name: str, path: Path, url: Optional[str] = None):
        self.name = name
        self.path = path
        self.url = url
        self.is_git = (path / '.git').exists()

    def clone(self) -> bool:
        """Clone repository if not exists or if empty"""
        # Check if path exists and has content
        if self.path.exists():
            # Check if directory has any templates (subdirectories)
            has_templates = any(item.is_dir() for item in self.path.iterdir()
                                if not item.name.startswith('.'))
            if has_templates:
                return True
            # Directory exists but is empty - remove and clone
            shutil.rmtree(self.path)

        if not self.url:
            return False

        print_info(f"Cloning {self.name} templates from {self.url}...")

        try:
            # Check if it's a GitHub tree URL (e.g., .../tree/main/subdir)
            github_info = parse_github_url(self.url)

            if github_info:
                clone_url, subdir = github_info

                # If no subdirectory, clone directly to target
                if not subdir:
                    print_info(f"-> Cloning to: {self.path}")
                    run_command(
                        ['git', 'clone', '--depth', '1', clone_url, str(self.path)],
                        verbose=True
                    )

                    # Keep .git directory for updates (don't remove)
                    # git_dir = self.path / '.git'
                    # if git_dir.exists():
                    #     shutil.rmtree(git_dir, ignore_errors=True)

                    print_success(f"Cloned {self.name} templates")
                    return True

                # Clone to temporary directory (only if subdir specified)
                temp_dir = self.path.parent / f"{self.path.name}_temp"
                if temp_dir.exists():
                    shutil.rmtree(temp_dir, ignore_errors=True)

                print_info(f"-> Cloning to temp: {temp_dir}")
                print_info(f"-> Extracting subdir: {subdir}")
                run_command(
                    ['git', 'clone', '--depth', '1', clone_url, str(temp_dir)],
                    verbose=True
                )

                # Move subdirectory contents to target
                source = temp_dir / subdir
                if not source.exists():
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    print_error(f"Subdirectory '{subdir}' not found in repository")
                    return False

                # Move subdirectory contents to target
                shutil.copytree(source, self.path)
                shutil.rmtree(temp_dir, ignore_errors=True)

                print_success(f"Cloned {self.name} templates")
                return True
            else:
                # Regular git URL - direct clone
                subprocess.run(
                    ['git', 'clone', '--depth', '1', self.url, str(self.path)],
                    check=True,
                    capture_output=True,
                    text=True
                )
                print_success(f"Cloned {self.name} templates")
                return True

        except subprocess.CalledProcessError as e:
            print_error(f"Failed to clone: {e.stderr}")
            return False
        except Exception as e:
            print_error(f"Failed to clone: {e}")
            return False

    def update(self) -> bool:
        """Update repository via git pull"""

        # Check if directory exists first
        if not self.path.exists():
            print_warning(f"{self.name} templates not found at {self.path}")
            print_info("Attempting to clone...")
            return self.clone()

        if not self.is_git:
            print_error(f"{self.name} is not a git repository")
            print()
            print_info("Templates were likely installed manually from archive.")
            print_info("To enable updates:")
            print()
            print("  1. Remove current templates:")
            print(f"     rm -rf {self.path}")
            print()
            print("  2. Clone from Git:")
            print(f"     gradleInit templates --update")
            print()
            print("     OR manually:")
            print(f"     git clone {self.url or 'REPO_URL'} {self.path}")
            print()
            return False

        print_info(f"Updating {self.name} templates...")

        try:
            # Fetch first
            subprocess.run(
                ['git', '-C', str(self.path), 'fetch'],
                check=True,
                capture_output=True,
                text=True
            )

            # Check if behind remote
            result = subprocess.run(
                ['git', '-C', str(self.path), 'rev-list', '--count', 'HEAD..@{u}'],
                capture_output=True,
                text=True
            )

            behind_count = int(result.stdout.strip() or '0')

            if behind_count == 0:
                print_success(f"{self.name} templates already up to date")
                return True

            # Get commit details before pulling
            log_result = subprocess.run(
                ['git', '-C', str(self.path), 'log', '--oneline', 'HEAD..@{u}'],
                capture_output=True,
                text=True
            )
            commit_details = log_result.stdout.strip()

            # Pull updates
            subprocess.run(
                ['git', '-C', str(self.path), 'pull'],
                check=True,
                capture_output=True,
                text=True
            )

            print_success(f"Updated {self.name} templates ({behind_count} new commits)")

            # Show commit details
            if commit_details:
                print()
                print_info("Changes:")
                for line in commit_details.split('\n'):
                    if line.strip():
                        print(f"     {line}")
                print()

            return True

        except subprocess.CalledProcessError as e:
            stderr = e.stderr.strip() if e.stderr else str(e)
            print_error(f"Git command failed: {stderr}")
            print()
            print_info("This usually means templates are not a git repository.")
            print_info("To fix:")
            print()
            print("  1. Remove current templates:")
            print(f"     rm -rf {self.path}")
            print()
            print("  2. Clone from Git:")
            print("     gradleInit templates --update")
            print()
            return False
        except Exception as e:
            print_error(f"Update failed: {e}")
            return False

    def list_templates(self) -> List[str]:
        """List available templates in repository"""
        if not self.path.exists():
            return []

        templates = []
        for item in self.path.iterdir():
            if item.is_dir() and not item.name.startswith('.'):
                if (item / 'TEMPLATE.md').exists() or list(item.glob('*.j2')):
                    templates.append(item.name)

        return sorted(templates)

    def get_template_path(self, template_name: str) -> Optional[Path]:
        """Get path to specific template"""
        template_path = self.path / template_name
        if template_path.exists() and template_path.is_dir():
            return template_path
        return None


class TemplateRepositoryManager:
    """Manage multiple template repositories"""

    def __init__(self, paths: GradleInitPaths):
        self.paths = paths
        self.repositories: Dict[str, TemplateRepository] = {}

        # Register official repository
        self.repositories['official'] = TemplateRepository(
            'official',
            paths.official_templates,
            TEMPLATES_REPO
        )

        # Scan for custom repositories
        self._scan_custom_repositories()

    def _scan_custom_repositories(self):
        """Scan custom templates directory"""
        if not self.paths.custom_templates.exists():
            return

        for item in self.paths.custom_templates.iterdir():
            if item.is_dir():
                repo = TemplateRepository(
                    f"custom/{item.name}",
                    item,
                    url=None
                )
                self.repositories[f"custom/{item.name}"] = repo

    def ensure_official_templates(self) -> bool:
        """Ensure official templates are cloned"""
        official = self.repositories['official']
        # clone() now handles checking if templates exist
        return official.clone()

    def update_all(self) -> Dict[str, bool]:
        """Update all git-based repositories"""
        results = {}
        for name, repo in self.repositories.items():
            if repo.is_git:
                results[name] = repo.update()
        return results

    def list_all_templates(self) -> List[Dict[str, str]]:
        """List all available templates from all repositories"""
        templates = []

        for repo_name, repo in self.repositories.items():
            for template_name in repo.list_templates():
                templates.append({
                    'name': template_name,
                    'repository': repo_name,
                    'path': str(repo.get_template_path(template_name))
                })

        return templates

    def find_template(self, template_spec: str) -> Optional[Path]:
        """
        Find template by name or URL across all repositories.

        Args:
            template_spec: Template name, local path, or GitHub URL

        Returns:
            Path to template directory or None
        """
        # 1. Check if it's a URL (GitHub or other git)
        if template_spec.startswith(('http://', 'https://', 'git@', 'github.com')):
            return self._handle_template_url(template_spec)

        # 2. Check if it's a local path
        path = Path(template_spec)
        if path.exists() and path.is_dir():
            if (path / "TEMPLATE.md").exists():
                return path.resolve()

        # 3. Try official repository
        self.ensure_official_templates()
        if 'official' in self.repositories:
            tmpl_path = self.repositories['official'].get_template_path(template_spec)
            if tmpl_path:
                return tmpl_path

        # 4. Try custom repositories
        for repo in self.repositories.values():
            tmpl_path = repo.get_template_path(template_spec)
            if tmpl_path:
                return tmpl_path

        return None

    def _handle_template_url(self, url: str) -> Optional[Path]:
        """Handle template from URL (GitHub or git)"""
        # Create cache directory name from URL hash
        cache_name = hashlib.md5(url.encode()).hexdigest()[:12]
        cache_dir = self.paths.cache_dir / cache_name

        # If already cached, return it
        if cache_dir.exists() and (cache_dir / "TEMPLATE.md").exists():
            print_info("Using cached template")
            return cache_dir

        # Download template
        print_info(f"Downloading template from {url}...")

        temp_repo = TemplateRepository("temp", cache_dir, url)
        if temp_repo.clone():
            if (cache_dir / "TEMPLATE.md").exists():
                return cache_dir
            else:
                print_error("Downloaded repository is not a valid template (missing TEMPLATE.md)")
                shutil.rmtree(cache_dir, ignore_errors=True)
                return None

        return None

    def add_custom_repository(self, name: str, url: str) -> bool:
        """Add a custom template repository"""
        repo_path = self.paths.custom_templates / name

        if repo_path.exists():
            print_error(f"Repository '{name}' already exists")
            return False

        repo = TemplateRepository(f"custom/{name}", repo_path, url)

        if repo.clone():
            self.repositories[f"custom/{name}"] = repo
            print_success(f"Added custom repository: {name}")
            return True

        return False


# ============================================================================
# Template Metadata & Arguments
# ============================================================================

@dataclass
class TemplateArgument:
    """Template-specific CLI argument definition"""
    name: str
    type: str
    help: str
    context_key: str
    default: Any = None
    choices: Optional[List[str]] = None
    required: bool = False


@dataclass
class TemplateVariable:
    """Template variable with metadata extracted from inline hints"""
    name: str                    # Variable name (e.g., "group")
    help_text: str              # Help text from hint
    sort_order: int             # Sort order for menu (default: 999)
    regex_pattern: Optional[str] = None  # Validation regex (e.g., "11|17|21")
    default_value: Optional[str] = None  # Default value
    locations: List[Tuple[Path, int]] = field(default_factory=list)  # [(file, line_number), ...]
    is_enhanced: bool = False   # True if has hint, False if plain {{ var }}

    def validate(self, value: str) -> Tuple[bool, str]:
        """
        Validate value against regex pattern

        Args:
            value: Value to validate

        Returns:
            (is_valid, error_message)
        """
        if not self.regex_pattern:
            return True, ""

        try:
            pattern = re.compile(f"^{self.regex_pattern}$")
            if pattern.match(str(value)):
                return True, ""
            else:
                return False, f"Value '{value}' does not match pattern: {self.regex_pattern}"
        except re.error as e:
            return False, f"Invalid regex pattern: {e}"


class TemplateHintParser:
    """
    Parse template files for variables with inline hints

    Supports two formats:
    1. Plain: {{ variable_name }}
    2. Enhanced: {{ @@[sort]|(regex)|[help_text]=[default]@@variable_name }}

    Enhanced format:
    - @@ markers delimit the hint
    - Optional sort order (e.g., 01|) for menu ordering
    - Optional regex pattern (e.g., |(11|17|21)|) for validation
    - Help text is shown in --help and interactive menu
    - Optional default value after = in help text
    - Variable name follows the second @@
    - | is used as separator (better than : for Windows paths, URLs, etc.)

    Examples:
        {{ @@01|Maven group ID (e.g. com.company)=com.example@@group }}
        {{ @@03|(11|17|21)|JDK version=21@@jdk_version }}
        {{ @@(h2|postgres|mysql)|Database type=h2@@db_type }}
        {{ @@04|(c:\\user|c:\\home)|Install Dir=c:\\home@@install_dir }}
        {{ @@02|Application version@@version }}
        {{ project_name }}

    Compiles to:
        {{ group }}, {{ jdk_version }}, {{ db_type }}, {{ install_dir }}, {{ version }}, {{ project_name }}
    """

    # Regex patterns
    ENHANCED_PATTERN = re.compile(
        r'\{\{\s*@@'                                # {{ @@
        r'(?:(\d+)\|)?'                             # Optional sort: 01|
        r'(?:\(([^)]+)\)\|)?'                       # Optional regex: (pattern)|
        r'([^@]+?)'                                 # Help text (non-greedy)
        r'@@'                                       # @@
        r'([a-zA-Z_][a-zA-Z0-9_]*)'                # Variable name
        r'\s*\}\}'                                  # }}
    )

    PLAIN_PATTERN = re.compile(
        r'\{\{\s*'                      # {{
        r'([a-zA-Z_][a-zA-Z0-9_]*)'    # Variable name
        r'\s*\}\}'                      # }}
    )

    def __init__(self, template_dir: Path):
        self.template_dir = template_dir
        self.variables: Dict[str, TemplateVariable] = {}

    def parse_templates(self) -> Dict[str, TemplateVariable]:
        """
        Parse all template files and extract variables

        Returns:
            Dict mapping variable name to TemplateVariable
        """
        # Find all template files
        template_files = self._find_template_files()

        # Parse each file
        for file_path in template_files:
            self._parse_file(file_path)

        return self.variables

    def _find_template_files(self) -> List[Path]:
        """Find all files that could contain Jinja2 templates"""
        extensions = [
            '.gradle.kts', '.gradle', '.kt', '.kts',
            '.properties', '.yml', '.yaml', '.xml',
            '.toml', '.json', '.md', '.txt', '.sh'
        ]

        files = []
        for ext in extensions:
            files.extend(self.template_dir.rglob(f'*{ext}'))

        # Exclude build artifacts, VCS and the Gradle cache. The 'gradle/'
        # directory itself is scanned because gradle/libs.versions.toml carries
        # version hints (e.g. the jdk hint); only gradle/wrapper (binaries and the
        # generated wrapper properties) is skipped.
        exclude_dirs = {'.git', 'build', '.gradle'}

        def _is_excluded(f: Path) -> bool:
            parts = f.parts
            if any(ex in parts for ex in exclude_dirs):
                return True
            for i in range(len(parts) - 1):
                if parts[i] == 'gradle' and parts[i + 1] == 'wrapper':
                    return True
            return False

        files = [f for f in files if not _is_excluded(f)]

        return files

    def _parse_file(self, file_path: Path):
        """Parse a single file for template variables"""
        try:
            content = file_path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, PermissionError):
            return

        lines = content.split('\n')

        for line_num, line in enumerate(lines, 1):
            # Try enhanced pattern first
            for match in self.ENHANCED_PATTERN.finditer(line):
                sort_str, regex_pattern, help_and_default, var_name = match.groups()
                sort_order = int(sort_str) if sort_str else 999

                # Extract help text and default value
                help_text = help_and_default.strip()
                default_value = None

                if '=' in help_text:
                    parts = help_text.rsplit('=', 1)  # Split from right to handle = in help text
                    help_text = parts[0].strip()
                    default_value = parts[1].strip() if len(parts) > 1 else None

                self._add_variable(
                    var_name=var_name,
                    help_text=help_text,
                    sort_order=sort_order,
                    regex_pattern=regex_pattern,
                    default_value=default_value,
                    file_path=file_path,
                    line_number=line_num,
                    is_enhanced=True
                )

            # Then check for plain variables (only if not already found as enhanced)
            for match in self.PLAIN_PATTERN.finditer(line):
                var_name = match.group(1)

                # Skip if already found as enhanced in this line
                if var_name not in self.variables or not self.variables[var_name].is_enhanced:
                    self._add_variable(
                        var_name=var_name,
                        help_text="",
                        sort_order=999,
                        regex_pattern=None,
                        default_value=None,
                        file_path=file_path,
                        line_number=line_num,
                        is_enhanced=False
                    )

    def _add_variable(self, var_name: str, help_text: str, sort_order: int,
                     regex_pattern: Optional[str], default_value: Optional[str],
                     file_path: Path, line_number: int, is_enhanced: bool):
        """Add or update a variable"""
        if var_name in self.variables:
            var = self.variables[var_name]
            var.locations.append((file_path, line_number))

            # If we found an enhanced version, upgrade plain to enhanced
            if is_enhanced and not var.is_enhanced:
                var.help_text = help_text
                var.sort_order = sort_order
                var.regex_pattern = regex_pattern
                var.default_value = default_value
                var.is_enhanced = True
        else:
            self.variables[var_name] = TemplateVariable(
                name=var_name,
                help_text=help_text,
                sort_order=sort_order,
                regex_pattern=regex_pattern,
                default_value=default_value,
                locations=[(file_path, line_number)],
                is_enhanced=is_enhanced
            )

    def get_sorted_variables(self) -> List[TemplateVariable]:
        """Get variables sorted by sort_order, then name"""
        return sorted(
            self.variables.values(),
            key=lambda v: (v.sort_order, v.name)
        )

    def compile_template(self, file_path: Path) -> str:
        """
        Compile template file by removing hints

        Converts:
          {{ @@01|(11|17|21)|Help text=default@@variable }}
        To:
          {{ variable }}

        Returns:
            Compiled template content
        """
        try:
            content = file_path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, PermissionError):
            return ""

        # Replace enhanced patterns with plain variables
        def replace_enhanced(match):
            _, _, _, var_name = match.groups()  # sort, regex, help, varname
            return '{{ ' + var_name + ' }}'

        compiled = self.ENHANCED_PATTERN.sub(replace_enhanced, content)
        return compiled


class TemplateMetadata:
    """
    Parse and manage template metadata

    Supports two sources:
    1. TEMPLATE.md YAML frontmatter (legacy)
    2. Inline hints in template files (new)

    Inline hints take precedence for discovered variables.

    Additionally manages compiled template cache to avoid
    re-compiling templates on every render.
    """

    def __init__(self, template_path: Path, compiled_cache_dir: Optional[Path] = None):
        self.template_path = template_path
        self.compiled_cache_dir = compiled_cache_dir
        self.metadata = self._parse_metadata()

        # Parse inline hints from template files
        self.hint_parser = TemplateHintParser(template_path)
        self.hint_variables = self.hint_parser.parse_templates()

        # Initialize compiled cache if provided
        if self.compiled_cache_dir:
            self._ensure_cache_structure()

    def _ensure_cache_structure(self):
        """Ensure compiled cache directory exists"""
        if self.compiled_cache_dir:
            self.compiled_cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_compiled_file_path(self, source_file: Path) -> Optional[Path]:
        """
        Get path for compiled version of template file

        Args:
            source_file: Original template file path

        Returns:
            Path to compiled file in cache, or None if no cache configured
        """
        if not self.compiled_cache_dir:
            return None

        # Create relative path from template root
        try:
            rel_path = source_file.relative_to(self.template_path)
        except ValueError:
            # File not in template directory
            return None

        # Create unique cache path based on template name and file path
        template_name = self.template_path.name
        cache_file = self.compiled_cache_dir / template_name / rel_path

        return cache_file

    def _is_cache_valid(self, source_file: Path, compiled_file: Path) -> bool:
        """
        Check if compiled cache is still valid

        Args:
            source_file: Original template file
            compiled_file: Compiled cache file

        Returns:
            True if cache is valid (compiled file is newer than source)
        """
        if not compiled_file.exists():
            return False

        source_mtime = source_file.stat().st_mtime
        compiled_mtime = compiled_file.stat().st_mtime

        return compiled_mtime >= source_mtime

    def get_compiled_content(self, source_file: Path) -> str:
        """
        Get compiled template content (cached or freshly compiled)

        This method handles caching logic:
        1. Check if compiled cache exists and is valid
        2. If valid, return cached content
        3. Otherwise, compile template and cache result

        Args:
            source_file: Original template file path

        Returns:
            Compiled template content (with hints removed)
        """
        # Get cache file path
        compiled_file = self._get_compiled_file_path(source_file)

        # If no cache configured, compile directly
        if not compiled_file:
            return self.hint_parser.compile_template(source_file)

        # Check if cache is valid
        if self._is_cache_valid(source_file, compiled_file):
            # Return cached content
            try:
                return compiled_file.read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError):
                # Cache corrupted, recompile
                pass

        # Compile template
        compiled_content = self.hint_parser.compile_template(source_file)

        # Cache compiled content
        try:
            compiled_file.parent.mkdir(parents=True, exist_ok=True)
            write_text_lf(compiled_file, compiled_content)
        except OSError:
            # Failed to cache, but we have compiled content
            pass

        return compiled_content

    def _parse_metadata(self) -> Dict[str, Any]:
        """Parse YAML frontmatter from TEMPLATE.md"""
        template_md = self.template_path / "TEMPLATE.md"

        if not template_md.exists():
            return {}

        content = template_md.read_text(encoding='utf-8')

        # Parse YAML frontmatter
        if content.startswith('---'):
            parts = content.split('---', 2)
            if len(parts) >= 3:
                frontmatter = parts[1].strip()

                if HAS_YAML:
                    try:
                        return yaml.safe_load(frontmatter) or {}
                    except yaml.YAMLError:
                        pass

                # Fallback: simple parsing
                return self._parse_simple_frontmatter(frontmatter)

        return {}

    def _parse_simple_frontmatter(self, frontmatter: str) -> Dict[str, Any]:
        """Simple YAML-like parser (fallback)"""
        result = {}
        for line in frontmatter.split('\n'):
            line = line.strip()
            if not line or line.startswith('#'):
                continue

            if ':' in line:
                key, value = line.split(':', 1)
                result[key.strip()] = value.strip().strip('"\'')

        return result

    def get_arguments(self) -> List[TemplateArgument]:
        """
        Get template-specific arguments

        Combines:
        1. Arguments from TEMPLATE.md (legacy)
        2. Variables from inline hints (new)

        Inline hints take precedence.
        """
        arguments = []
        seen_names = set()

        # First, add variables from inline hints
        _VERSION_POLICY_HELP = (
            'Version-update policy for catalog libraries: @pin (never, default), '
            '@* (latest), @^ (minor), @~ (patch), or a range like @>=1.0.0. '
            'Shortcut: --latest = @*. Quote it, e.g. "@*".'
        )
        for var in self.hint_parser.get_sorted_variables():
            if var.name == 'version_policy':
                _help = _VERSION_POLICY_HELP
            elif var.is_enhanced:
                _help = var.help_text
            else:
                _help = f"Set {var.name}"
            arguments.append(TemplateArgument(
                name=var.name,
                type='string',
                help=_help,
                context_key=var.name,
                default=var.default_value,  # Use default from hint
                choices=None,
                required=False
            ))
            seen_names.add(var.name)

        # Then add from TEMPLATE.md (if not already added)
        args_data = self.metadata.get('arguments', [])
        for arg_data in args_data:
            if not isinstance(arg_data, dict):
                continue

            name = arg_data.get('name', '')
            if name and name not in seen_names:
                arguments.append(TemplateArgument(
                    name=name,
                    type=arg_data.get('type', 'string'),
                    help=arg_data.get('help', ''),
                    context_key=arg_data.get('context_key', name.replace('-', '_')),
                    default=arg_data.get('default'),
                    choices=arg_data.get('choices'),
                    required=arg_data.get('required', False)
                ))

        return arguments

    def get_name(self) -> str:
        return self.metadata.get('name', self.template_path.name)

    def get_description(self) -> str:
        return self.metadata.get('description', 'No description')

    def get_version(self) -> str:
        return self.metadata.get('version', '1.0.0')

    def get_tags(self) -> List[str]:
        tags = self.metadata.get('tags', [])
        if isinstance(tags, str):
            return [t.strip() for t in tags.split(',')]
        return tags

    def get_requirements(self) -> Dict[str, str]:
        """Get template requirements"""
        return self.metadata.get('requirements', {})

    def get_hint_variables(self) -> Dict[str, TemplateVariable]:
        """Get variables discovered from inline hints"""
        return self.hint_variables

    def get_template_hints(self) -> List[TemplateVariable]:
        """
        Get list of template variables with hints

        Returns sorted list of TemplateVariable objects from inline hints
        """
        return self.hint_parser.get_sorted_variables()

    def get_raw_copy_files(self) -> set:
        """
        Get set of files that should be copied without Jinja2 processing.

        These files are copied as-is (raw copy) without template rendering
        and are defined in TEMPLATE.md under 'raw_copy' list.

        Returns:
            Set of filenames that should be raw copied
        """
        raw_copy = self.metadata.get('raw_copy', [])
        if isinstance(raw_copy, list):
            return set(raw_copy)
        return set()

    def compile_template_file(self, file_path: Path) -> str:
        """
        Compile a template file by removing inline hints

        Uses caching to avoid recompiling unchanged templates.
        Cache is invalidated when source file is modified.

        Returns compiled content ready for Jinja2
        """
        return self.get_compiled_content(file_path)


# ============================================================================
# Dynamic CLI Builder
# ============================================================================

class DynamicCLIBuilder:
    """Build CLI parser with dynamic template-specific arguments"""

    @staticmethod
    def create_base_parser() -> argparse.ArgumentParser:
        """Create parser with base arguments"""

        # Load maven_recent_hours from config for help text
        recent_hours = 48  # Default
        try:
            config_file = Path.home() / '.gradleInit' / 'config'
            if config_file.exists():
                config = load_config(config_file)
                recent_hours = config.get('versions', {}).get('maven_recent_hours', 48)
        except Exception:
            pass

        parser = argparse.ArgumentParser(
            description=f'Gradle Project Initializer v{SCRIPT_VERSION}',
            formatter_class=argparse.RawDescriptionHelpFormatter,
            add_help=True
        )

        # Add version argument
        parser.add_argument('-v', '--version', action='version',
                          version=f'gradleInit v{SCRIPT_VERSION}')

        # Package management for CI
        parser.add_argument('--install-deps', action='store_true',
                          help='Auto-install missing Python packages (for CI)')

        # Self-update
        parser.add_argument('--update', action='store_true',
                          help="Update gradleInit (use '--update all' for tool + templates + modules)")

        # Scoop integration (only show if SCOOP env is set)
        if SCOOP_DIR:
            if are_scoop_shims_installed():
                parser.add_argument('--scoop-shims-uninstall', action='store_true',
                                    help='Uninstall Scoop shims')
            else:
                parser.add_argument('--scoop-shims-install', action='store_true',
                                    help='Install Scoop shims for system-wide access')

        subparsers = parser.add_subparsers(dest='command', help='Commands')

        # INIT COMMAND
        init_parser = subparsers.add_parser('init',
                                            help='Initialize new project',
                                            add_help=False)

        init_parser.add_argument('project_name', nargs='?',
                                 help='Project name')

        # Base arguments
        base_group = init_parser.add_argument_group('Base arguments')
        base_group.add_argument('--template',
                                help='Template name, local template directory (contains TEMPLATE.md) '
                                     'or Git URL')
        base_group.add_argument('--group',
                                help='Project group ID')
        base_group.add_argument('--project-version', dest='project_version',
                                help='Project version')
        base_group.add_argument('--author',
                                help='Author name')
        base_group.add_argument('--email',
                                help='Author email')
        base_group.add_argument('--license',
                                choices=['MIT', 'Apache-2.0', 'GPL-3.0', 'Proprietary'],
                                help='License')

        # Version arguments
        versions_group = init_parser.add_argument_group('Version arguments')
        versions_group.add_argument('--gradle-distribution-url', dest='gradle_distribution_url',
                                    help='Wrapper distributionUrl (internal mirror or file:// path) '
                                         'for offline builds; passed to gradle wrapper')
        versions_group.add_argument('--gradle-version',
                                    help='Gradle version (e.g. 9.2.0) or "latest"')
        versions_group.add_argument('--select-gradle-version', action='store_true',
                                    help='Interactively select Gradle version')
        versions_group.add_argument('--kotlin-version',
                                    help='Kotlin version')
        versions_group.add_argument('--jdk-version',
                                    help='JDK version')

        # Control flags
        control_group = init_parser.add_argument_group('Control flags')
        control_group.add_argument('--config', action='append',
                                   metavar='KEY=VALUE',
                                   help='Set configuration value (can be used multiple times)')
        control_group.add_argument('--interactive', '-i', action='store_true',
                                   help='Enable interactive mode for prompts')
        control_group.add_argument('--no-interactive', action='store_true',
                                   help='Disable interactive mode')
        control_group.add_argument('--dry-run', action='store_true',
                                   help='Show what would be created')
        control_group.add_argument('--latest', action='store_true',
                                   help='Use @* (always update) instead of @pin for version constraints')
        control_group.add_argument('-h', '--help', action='store_true',
                                   help='Show help')

        # TEMPLATES COMMAND
        templates_parser = subparsers.add_parser('templates',
                                                 help='Manage templates')
        templates_parser.add_argument('--list', action='store_true',
                                      help='List templates')
        templates_parser.add_argument('--info', metavar='NAME',
                                      help='Show template info')
        templates_parser.add_argument('--update', action='store_true',
                                      help='Update repositories')
        templates_parser.add_argument('--add-repo', nargs=2,
                                      metavar=('NAME', 'URL'),
                                      help='Add custom repository')

        # CONFIG COMMAND
        config_parser = subparsers.add_parser('config',
                                              help='Manage configuration')
        config_parser.add_argument('--show', action='store_true',
                                   help='Show configuration')
        config_parser.add_argument('--init', action='store_true',
                                   help='Initialize configuration')

        # VERSIONS COMMAND
        versions_parser = subparsers.add_parser('versions',
                                                 help='Check and update dependency versions')
        versions_parser.add_argument('--check', action='store_true',
                                      help='Check for available updates')
        versions_parser.add_argument('--update', action='store_true',
                                      help='Update dependencies')
        versions_parser.add_argument('--yes', '-y', action='store_true',
                                      help='Apply updates without confirmation')
        versions_parser.add_argument('--include-recent', action='store_true',
                                      help=f'Include versions released less than {recent_hours} hours ago')
        versions_parser.add_argument('--latest', action='store_true',
                                      help='Force every URL-backed entry to the newest release, '
                                           'ignoring @pin (used to refresh template catalogs)')
        versions_parser.add_argument('--audit-sources', action='store_true',
                                      help='Cross-check every entry against BOTH registries '
                                           '(Maven Central and Gradle Plugin Portal) to detect '
                                           'stale mirrors and wrong source URLs')
        versions_parser.add_argument('--fix', action='store_true',
                                      help='With --audit-sources: rewrite catalog source URLs '
                                           'to the suggested authoritative registry')
        versions_parser.add_argument('dependency', nargs='?',
                                      help='Specific dependency to update (optional)')

        # KEYS COMMAND (Security)
        keys_parser = subparsers.add_parser('keys',
                                             help='Manage signing keys')
        keys_parser.add_argument('--generate', metavar='NAME',
                                  help='Generate new keypair')
        keys_parser.add_argument('--import', dest='import_key', nargs=2,
                                  metavar=('NAME', 'PATH_OR_URL'),
                                  help='Import public key')
        keys_parser.add_argument('--export', metavar='NAME',
                                  help='Export public key (for sharing)')
        keys_parser.add_argument('--list', action='store_true',
                                  help='List all keys')
        keys_parser.add_argument('--delete', metavar='NAME',
                                  help='Delete a key')

        # SIGN COMMAND (Security)
        sign_parser = subparsers.add_parser('sign',
                                             help='Sign a repository')
        sign_parser.add_argument('--repo', required=True,
                                  help='Path to repository')
        sign_parser.add_argument('--key', required=True,
                                  help='Name of private key to use')

        # VERIFY COMMAND (Security)
        verify_parser = subparsers.add_parser('verify',
                                               help='Verify repository signature')
        verify_parser.add_argument('--repo', required=True,
                                    help='Path to repository')
        verify_parser.add_argument('--key',
                                    help='Name of public key (default: official)')

        # MODULES COMMAND
        modules_parser = subparsers.add_parser('modules',
                                                help='Manage modules')
        modules_parser.add_argument('--list', action='store_true',
                                     help='List module repositories')
        modules_parser.add_argument('--info', action='store_true',
                                     help='Show modules info')
        modules_parser.add_argument('--download', action='store_true',
                                     help='Download modules')
        modules_parser.add_argument('--update', action='store_true',
                                     help='Update modules')
        modules_parser.add_argument('--add-repo', nargs=2,
                                     metavar=('NAME', 'URL'),
                                     help='Add module repository')
        modules_parser.add_argument('--remove-repo', metavar='NAME',
                                     help='Remove module repository')
        modules_parser.add_argument('--key', metavar='KEYNAME',
                                     help='Key for signature verification')
        modules_parser.add_argument('--unverified', action='store_true',
                                     help='Add repository without signature verification')

        # SUBPROJECT COMMAND
        subproject_parser = subparsers.add_parser('subproject',
                                                   help='Add a subproject to existing multi-module project',
                                                   add_help=False)
        subproject_parser.add_argument('name',
                                        help='Subproject name/directory')
        subproject_parser.add_argument('--template', '-t', required=True,
                                        help='Template for the subproject: name, local template '
                                             'directory (contains TEMPLATE.md) or Git URL')
        subproject_parser.add_argument('--group', '-g',
                                        help='Override group ID (default: group of the root project)')
        subproject_parser.add_argument('--config', action='append',
                                        metavar='KEY=VALUE',
                                        help='Set configuration value (can be used multiple times); '
                                             'package=... overrides the derived package '
                                             '<root group>.<module suffix>, server_port=... the '
                                             'next free port of server templates')
        subproject_parser.add_argument('--interactive', '-i', action='store_true',
                                        help='Interactive mode')
        subproject_parser.add_argument('--latest', action='store_true',
                                        help='Use @* (always update) instead of @pin for version constraints')
        subproject_parser.add_argument('-h', '--help', action='store_true',
                                        help='Show help (includes template-specific options)')

        return parser

    @staticmethod
    def add_template_arguments(parser: argparse.ArgumentParser,
                               template_metadata: TemplateMetadata) -> argparse.ArgumentParser:
        """Add template-specific arguments"""

        arguments = template_metadata.get_arguments()

        if not arguments:
            return parser

        # Find init subparser
        for action in parser._subparsers._actions:
            if isinstance(action, argparse._SubParsersAction):
                init_parser = action.choices.get('init')
                if init_parser:
                    break
        else:
            return parser

        # Create argument group
        template_name = template_metadata.get_name()
        group = init_parser.add_argument_group(
            f'{template_name} arguments',
            f'Template-specific options for {template_name}'
        )

        for arg in arguments:
            if not arg.name:
                continue

            arg_name = f'--{arg.name}'
            kwargs = {'help': arg.help, 'dest': arg.context_key}

            if arg.type == 'boolean':
                kwargs['action'] = 'store_true'
                # store_true defaults to False, which would land in the context
                # before the template default and silently override a
                # 'default: true' (e.g. enable_kover). None = "not given".
                kwargs['default'] = None
            elif arg.type == 'choice':
                kwargs['choices'] = arg.choices
                # Don't set default - let ContextBuilder handle it with proper priority
                if arg.choices:
                    kwargs['metavar'] = '{' + ','.join(arg.choices) + '}'
            elif arg.type == 'string':
                kwargs['type'] = str
                # Don't set default - let ContextBuilder handle it with proper priority
            elif arg.type == 'integer':
                kwargs['type'] = int
                # Don't set default - let ContextBuilder handle it with proper priority

            # version_policy carries a curated help from get_arguments(); just
            # give it a clean metavar for the usage line.
            if arg.name == 'version_policy':
                kwargs['metavar'] = 'POLICY'

            if arg.required:
                kwargs['required'] = True

            try:
                group.add_argument(arg_name, **kwargs)
            except argparse.ArgumentError:
                pass

        return parser


# ============================================================================
# Template Engine - Context Builder
# ============================================================================

class ContextBuilder:
    """Build Jinja2 rendering context with priority resolution"""

    def __init__(self,
                 config: Dict[str, Any],
                 env_vars: Dict[str, str],
                 cli_args: Dict[str, Any],
                 template_metadata: TemplateMetadata):
        """
        Initialize context builder

        Args:
            config: Configuration from .gradleInit file
            env_vars: Environment variables
            cli_args: CLI arguments
            template_metadata: Template metadata
        """
        self.config = config
        self.env_vars = env_vars
        self.cli_args = cli_args
        self.template_metadata = template_metadata

    def build_context(self) -> Dict[str, Any]:
        """
        Build complete rendering context with priority resolution

        Priority: CLI Args > ENV Vars > Config Defaults

        Returns:
            Complete context dictionary for Jinja2
        """
        context = {}

        # 1. Base defaults from config
        if 'defaults' in self.config:
            context.update(self.config['defaults'])

        # 2. Custom values from config
        if 'custom' in self.config:
            context.update(self.config['custom'])

        # 3. Environment variables (GRADLE_INIT_* prefix)
        for key, value in self.env_vars.items():
            if key.startswith('GRADLE_INIT_'):
                config_key = key[12:].lower()  # Remove GRADLE_INIT_ prefix
                context[config_key] = self._parse_env_value(value)

        # 4. CLI arguments (highest priority)
        for key, value in self.cli_args.items():
            if value is not None and key not in ['help', 'func', 'command', 'config']:
                context[key] = value

        # 4a. Process --config KEY=VALUE arguments
        if 'config' in self.cli_args and self.cli_args['config']:
            for config_str in self.cli_args['config']:
                if '=' in config_str:
                    key, value = config_str.split('=', 1)
                    # Support nested keys (e.g., spring.modules)
                    if '.' in key:
                        # Convert "spring.modules" to nested dict access
                        keys = key.split('.')
                        # For simplicity, flatten to underscore
                        flat_key = '_'.join(keys)
                        context[flat_key] = self._parse_env_value(value)
                    else:
                        context[key] = self._parse_env_value(value)

        # 5. Computed values
        context['timestamp'] = datetime.now().isoformat()
        context['year'] = datetime.now().year
        context['date'] = datetime.now().strftime('%Y-%m-%d')
        # group_path / package / package_path (see apply_package_context)
        apply_package_context(context)

        # 6. Template-specific defaults
        template_args = self.template_metadata.get_arguments()
        for arg in template_args:
            if arg.context_key not in context:
                if arg.default is not None:
                    context[arg.context_key] = arg.default
                else:
                    # Variables without defaults get empty string (allows optional variables)
                    context[arg.context_key] = ""

        apply_package_context(context)
        return context

    @staticmethod
    def _parse_env_value(value: str) -> Any:
        """
        Parse environment variable value

        Supports:
        - Boolean: true/false (case-insensitive)
        - Integer: numeric values
        - List: comma-separated values
        - String: everything else

        Args:
            value: Environment variable value

        Returns:
            Parsed value
        """
        # Boolean
        if value.lower() in ('true', 'yes', '1'):
            return True
        if value.lower() in ('false', 'no', '0'):
            return False

        # Integer
        try:
            return int(value)
        except ValueError:
            pass

        # List (comma-separated)
        if ',' in value:
            return [v.strip() for v in value.split(',')]

        # String
        return value


# ============================================================================
# Template Engine - Jinja2 Setup
# ============================================================================

def setup_jinja2_environment(template_path: Path, context: Dict[str, Any] = None) -> jinja2.Environment:
    """
    Setup Jinja2 environment with custom filters and tests

    Args:
        template_path: Path to template directory
        context: Template context for config function

    Returns:
        Configured Jinja2 environment
    """
    loader = jinja2.FileSystemLoader(str(template_path))

    env = jinja2.Environment(
        loader=loader,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined  # Fail on undefined variables
    )

    # Custom filters for naming conventions
    env.filters['camelCase'] = lambda s: _to_camel_case(s)
    env.filters['PascalCase'] = lambda s: _to_pascal_case(s)
    env.filters['snake_case'] = lambda s: _to_snake_case(s)
    env.filters['kebab_case'] = lambda s: _to_kebab_case(s)
    env.filters['package_path'] = lambda s: s.replace('.', '/')

    # Custom filters for text manipulation
    env.filters['capitalize_first'] = lambda s: s[0].upper() + s[1:] if s else s
    env.filters['lower_first'] = lambda s: s[0].lower() + s[1:] if s else s

    # Custom datetime filters
    def format_datetime(dt_str: str, fmt: str = '%Y-%m-%d %H:%M:%S') -> str:
        """Format a datetime string or datetime object"""
        try:
            if isinstance(dt_str, str):
                # Try parsing ISO format first
                dt = datetime.fromisoformat(dt_str)
            elif isinstance(dt_str, datetime):
                dt = dt_str
            else:
                return str(dt_str)
            return dt.strftime(fmt)
        except (ValueError, AttributeError):
            return str(dt_str)

    env.filters['datetime'] = format_datetime
    env.filters['date'] = lambda dt, fmt='%Y-%m-%d': format_datetime(dt, fmt)
    env.filters['time'] = lambda dt, fmt='%H:%M:%S': format_datetime(dt, fmt)

    # Custom tests
    env.tests['springboot'] = lambda x: 'springboot' in str(x).lower()
    env.tests['ktor'] = lambda x: 'ktor' in str(x).lower()

    # Add utility functions as globals
    env.globals['now'] = datetime.now
    env.globals['datetime'] = datetime

    # Add environment access
    import os as _os
    env.globals['env'] = _os.environ.get
    env.globals['getenv'] = _os.getenv

    # Add config function as global
    if context:
        def config(key: str, default: Any = None) -> Any:
            """
            Get config value by dot-notation key with default fallback
            Example: config('custom.company', 'Unknown')
            """
            keys = key.split('.')
            value = context
            for k in keys:
                if isinstance(value, dict) and k in value:
                    value = value[k]
                else:
                    return default
            return value

        env.globals['config'] = config

    return env


def _to_camel_case(s: str) -> str:
    """Convert string to camelCase"""
    # Handle PascalCase/camelCase by inserting delimiters before uppercase
    s_with_delimiters = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', s)
    s_with_delimiters = re.sub('([a-z0-9])([A-Z])', r'\1_\2', s_with_delimiters)

    # Split on delimiters
    parts = re.split(r'[-_\s]+', s_with_delimiters)
    if not parts:
        return s
    return parts[0].lower() + ''.join(p.capitalize() for p in parts[1:])


def _to_pascal_case(s: str) -> str:
    """Convert string to PascalCase"""
    parts = re.split(r'[-_\s]+', s)
    return ''.join(p.capitalize() for p in parts)


def _to_snake_case(s: str) -> str:
    """Convert string to snake_case"""
    # Insert underscore before uppercase letters
    s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', s)
    # Insert underscore before uppercase letters preceded by lowercase
    s2 = re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1)
    # Replace spaces and hyphens with underscores
    s3 = re.sub(r'[-\s]+', '_', s2)
    return s3.lower()


def _to_kebab_case(s: str) -> str:
    """Convert string to kebab-case"""
    snake = _to_snake_case(s)
    return snake.replace('_', '-')


# ============================================================================
# Template Engine - Project Generator
# ============================================================================

def find_empty_catalog_versions(catalog_path: Path) -> List[str]:
    """Return names of [versions] entries whose value rendered empty.

    An empty version in a Gradle version catalog (e.g. kotlin = "") is always
    invalid and makes Gradle reject the catalog, so this is used as a guard after
    rendering a generated project.
    """
    if not catalog_path.exists():
        return []
    empty: List[str] = []
    in_versions = False
    for raw_line in catalog_path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if line.startswith('['):
            in_versions = (line == '[versions]')
            continue
        if in_versions and not line.startswith('#') and '=' in line:
            key, _, value = line.partition('=')
            if value.strip().strip('"').strip("'") == '':
                empty.append(key.strip())
    return empty


class ProjectGenerator:
    """Generate project from template using Jinja2"""

    # Text file extensions that should be rendered
    TEXT_EXTENSIONS = {
        '.kt', '.kts', '.java', '.scala',  # JVM languages
        '.xml', '.json', '.toml', '.yaml', '.yml', '.properties',  # Config
        '.gradle', '.gradle.kts',  # Gradle
        '.md', '.txt', '.adoc', '.rst',  # Documentation
        '.gitignore', '.gitattributes', '.editorconfig',  # Git/Editor
        '.sh', '.bat', '.ps1',  # Scripts
        '.html', '.css', '.js', '.ts',  # Web
        '.sql',  # Database
        ''  # Files without extension (like Dockerfile)
    }

    # Files/directories to skip
    SKIP_PATTERNS = {
        'TEMPLATE.md',  # Template metadata
        '.git',  # Git directory
        '__pycache__',  # Python cache
        '.DS_Store',  # macOS
        'Thumbs.db',  # Windows
    }

    # Suffix for raw files (copied without Jinja2 processing, suffix removed)
    RAW_SUFFIX = '.raw'

    def __init__(self,
                 template_path: Path,
                 context: Dict[str, Any],
                 target_path: Path,
                 template_metadata: Optional['TemplateMetadata'] = None):
        """
        Initialize project generator

        Args:
            template_path: Path to template directory
            context: Rendering context
            target_path: Where to create the project
            template_metadata: Optional template metadata for hint compilation
        """
        self.template_path = template_path
        # Template argument defaults (TEMPLATE.md), applied here so a context
        # assembled without the ContextBuilder (tests, scripted use) still has
        # every variable the templates reference (e.g. enable_kover=true).
        if template_metadata is not None:
            try:
                for arg in template_metadata.get_arguments():
                    if arg.context_key not in context:
                        context[arg.context_key] = arg.default if arg.default is not None else ""
            except Exception:
                pass
        # group_path / package / package_path: derived here so they are available
        # however the context was assembled (tests, scripted use).
        apply_package_context(context)
        self.context = context
        self.target_path = target_path
        self.template_metadata = template_metadata
        self.jinja_env = setup_jinja2_environment(template_path, context)
        # Optional wrapper distributionUrl (internal mirror / file path) for
        # offline builds; forwarded to 'gradle wrapper'.
        self.gradle_distribution_url: Optional[str] = context.get('gradle_distribution_url') or None

    def generate(self) -> bool:
        """
        Generate project from template

        Returns:
            True if successful

        Raises:
            Exception: If generation fails
        """
        try:
            # 1. Validate target doesn't exist or is empty
            if self.target_path.exists():
                if any(self.target_path.iterdir()):
                    print_error(f"Target directory not empty: {self.target_path}")
                    return False
            else:
                self.target_path.mkdir(parents=True, exist_ok=True)

            # 2. Process template files
            print_info("Processing template files...")
            self._process_directory(self.template_path, self.target_path)

            # 2b. Guard: a generated version catalog must not contain empty
            # versions. An empty entry (e.g. kotlin = "") makes Gradle reject the
            # catalog and the wrapper step fail, leaving an unusable project.
            empty_versions = find_empty_catalog_versions(
                self.target_path / 'gradle' / 'libs.versions.toml')
            if empty_versions:
                print_error(
                    "Generated version catalog has empty version(s): "
                    + ", ".join(empty_versions))
                print_info(
                    "A required version was not provided. Set it via the matching "
                    "CLI option (e.g. --kotlin-version), the config defaults, or "
                    "--config, then generate again.")
                return False

            # 2c. LICENSE for the README badge (none for Proprietary)
            license_file = write_license_file(self.target_path, self.context)
            if license_file:
                print_info(f"  [OK] LICENSE ({self.context.get('license')})")

            # 2d. README badges from the generated catalog (template-specific
            # versions such as Ktor are not context variables)
            sync_readme_badges(self.target_path)

            # 3. Post-generation tasks
            self._run_post_generation_tasks()

            print_success("Project structure created")
            return True

        except jinja2.TemplateError as e:
            print_error(f"Template rendering error: {e}")
            raise
        except Exception as e:
            print_error(f"Project generation failed: {e}")
            raise

    def _process_directory(self, source_dir: Path, target_dir: Path):
        """
        Recursively process template directory

        Args:
            source_dir: Source template directory
            target_dir: Target project directory
        """
        for item in source_dir.iterdir():
            # Skip unwanted files/directories
            if self._should_skip(item):
                continue

            # Calculate relative path
            rel_path = item.relative_to(self.template_path)

            # Render path (for dynamic names)
            rendered_rel_path = self._render_path(str(rel_path))
            target_item = self.target_path / rendered_rel_path

            if item.is_dir():
                # Create directory
                target_item.mkdir(parents=True, exist_ok=True)
                # Process subdirectory
                self._process_directory(item, target_item)
            else:
                # Process file
                self._process_file(item, target_item)

    def _process_file(self, source_file: Path, target_file: Path):
        """
        Process single template file

        Args:
            source_file: Source template file
            target_file: Target project file
        """
        # Check if this is a raw file (bypass Jinja2, remove .raw suffix)
        is_raw = source_file.name.endswith(self.RAW_SUFFIX)
        if is_raw:
            # Remove .raw suffix from target filename
            target_file = target_file.parent / target_file.name[:-len(self.RAW_SUFFIX)]

        # Ensure parent directory exists
        target_file.parent.mkdir(parents=True, exist_ok=True)

        if is_raw:
            # Raw files: copy without Jinja2 processing
            self._copy_raw_file(source_file, target_file)
        elif self._is_text_file(source_file):
            # Text files: render with Jinja2
            self._render_text_file(source_file, target_file)
        else:
            # Binary files: copy as-is
            self._copy_binary_file(source_file, target_file)

    def _render_text_file(self, source_file: Path, target_file: Path):
        """
        Render text file with Jinja2

        If template_metadata is available, compiles the template first
        to remove inline hints before Jinja2 rendering.

        Args:
            source_file: Source template file
            target_file: Target project file
        """
        try:
            # Get template relative path
            rel_path = source_file.relative_to(self.template_path)

            # Compile template if metadata available (removes inline hints)
            if self.template_metadata:
                compiled_content = self.template_metadata.compile_template_file(source_file)
                # Render directly from string
                template = self.jinja_env.from_string(compiled_content)
                content = template.render(**self.context)
            else:
                # Legacy: direct template rendering
                # Convert to forward slashes for Jinja2 (cross-platform)
                template_name = str(rel_path).replace('\\', '/')
                # Load and render template
                template = self.jinja_env.get_template(template_name)
                content = template.render(**self.context)

            # Write rendered content
            write_text_lf(target_file, content)

            # Log the rendered path (e.g. src/main/java/com/example/X.java), not
            # the template path with its {{ package_path }} placeholder.
            try:
                shown = target_file.relative_to(self.target_path)
            except ValueError:
                shown = rel_path
            print_info(f"  [OK] {shown}")

        except jinja2.UndefinedError as e:
            print_error(f"Undefined variable in {source_file.name}: {e}")
            raise
        except Exception as e:
            print_error(f"Error rendering {source_file.name}: {e}")
            raise

    def _copy_binary_file(self, source_file: Path, target_file: Path):
        """
        Copy binary file as-is

        Args:
            source_file: Source file
            target_file: Target file
        """
        shutil.copy2(source_file, target_file)
        rel_path = source_file.relative_to(self.template_path)
        print_info(f"  -> {rel_path}")

    def _copy_raw_file(self, source_file: Path, target_file: Path):
        """
        Copy raw file as-is (no Jinja2 processing, .raw suffix already removed from target)

        Raw files are used for scripts that contain shell syntax conflicting
        with Jinja2 (e.g., ${VAR} in bash scripts).

        Args:
            source_file: Source file (with .raw suffix)
            target_file: Target file (without .raw suffix)
        """
        shutil.copy2(source_file, target_file)
        rel_path = source_file.relative_to(self.template_path)
        # Show target name without .raw suffix
        target_name = target_file.name
        print_info(f"  -> {rel_path} -> {target_name}")

    def _render_path(self, path: str) -> str:
        """
        Render template variables in path

        Args:
            path: Path with potential template variables

        Returns:
            Rendered path
        """
        try:
            template = self.jinja_env.from_string(path)
            return template.render(**self.context)
        except jinja2.TemplateError:
            # If rendering fails, return original path
            return path

    def _is_text_file(self, file_path: Path) -> bool:
        """
        Check if file should be treated as text (rendered)

        Args:
            file_path: File to check

        Returns:
            True if file should be rendered as text
        """
        return file_path.suffix in self.TEXT_EXTENSIONS

    def _should_skip(self, path: Path) -> bool:
        """
        Check if file/directory should be skipped

        Args:
            path: Path to check

        Returns:
            True if should be skipped
        """
        # Skip known patterns
        if path.name in self.SKIP_PATTERNS:
            return True
        # Skip .subproject files (used only for subproject command)
        if path.name.endswith('.subproject'):
            return True
        return False

    def _run_post_generation_tasks(self):
        """Run post-generation tasks (gradle wrapper, git init, etc.)"""
        print_info("Running post-generation tasks...")

        # Generate Gradle Wrapper if build.gradle.kts, build.gradle, or settings.gradle.kts exists
        gradle_build = self.target_path / 'build.gradle.kts'
        if not gradle_build.exists():
            gradle_build = self.target_path / 'build.gradle'

        settings_gradle = self.target_path / 'settings.gradle.kts'
        if not settings_gradle.exists():
            settings_gradle = self.target_path / 'settings.gradle'

        if gradle_build.exists() or settings_gradle.exists():
            self._generate_gradle_wrapper()

        self._initialize_git_repository()

    def _initialize_git_repository(self):
        """git init, add, mark gradlew executable in the index, initial commit."""
        if GIT_AVAILABLE:
            try:
                # Git init
                print_info("Executing: git init")
                print_info(f"Working directory: {self.target_path}")
                result = subprocess.run(
                    ['git', 'init'],
                    cwd=self.target_path,
                    capture_output=True,
                    text=True,
                    check=True
                )
                if result.stdout.strip():
                    print(f"  {result.stdout.strip()}")

                # Git add
                print_info("Executing: git add .")
                result = subprocess.run(
                    ['git', 'add', '.'],
                    cwd=self.target_path,
                    capture_output=True,
                    text=True,
                    check=True
                )

                # The executable bit lives in the Git index, not only in the
                # filesystem: on Windows (core.fileMode=false) os.chmod has no
                # effect and gradlew / *.sh would be committed as 100644, so a
                # Linux/macOS checkout could not run them.
                listed = subprocess.run(
                    ['git', 'ls-files', '-z', '--', 'gradlew', '*.sh'],
                    cwd=self.target_path,
                    capture_output=True,
                    text=True,
                    check=True
                )
                scripts = [name for name in listed.stdout.split('\0') if name]
                if scripts:
                    print_info("Executing: git update-index --chmod=+x " + ' '.join(scripts))
                    subprocess.run(
                        ['git', 'update-index', '--chmod=+x', '--', *scripts],
                        cwd=self.target_path,
                        capture_output=True,
                        text=True,
                        check=True
                    )

                # Git commit
                print_info("Executing: git commit -m 'Initial commit from gradleInit'")
                result = subprocess.run(
                    ['git', 'commit', '-m', 'Initial commit from gradleInit'],
                    cwd=self.target_path,
                    capture_output=True,
                    text=True,
                    check=True
                )
                if result.stdout.strip():
                    print(f"  {result.stdout.strip()}")

                print_success("Git repository initialized")

            except subprocess.CalledProcessError as e:
                print_warning(f"Git initialization failed")
                if e.stderr:
                    print_info("Error output:")
                    for line in e.stderr.strip().split('\n'):
                        print(f"  {line}")
        else:
            print_info("Git not available - skipping repository initialization")

    def _generate_gradle_wrapper(self):
        """
        Generate the Gradle Wrapper in an empty scratch project and copy the
        four wrapper files into the target.

        The wrapper is project-independent (gradlew, gradlew.bat,
        gradle/wrapper/gradle-wrapper.jar and .properties), so there is no
        reason to run 'gradle wrapper' inside the generated project: there it
        would first configure the real build - compiling buildSrc with the
        kotlin-dsl on a cold cache (60s+ in a multiproject) and tripping over
        any build-file problem. In the scratch project the task is a few
        seconds, deterministic, and cannot interfere with the generated files.
        """
        gradlew = self.target_path / ('gradlew.bat' if IS_WINDOWS else 'gradlew')
        if gradlew.exists():
            print_info("Gradle Wrapper already exists")
            return

        gradle_version = self.context.get('gradle_version') or DEFAULT_GRADLE_VERSION
        manual_hint = f"gradle wrapper --gradle-version {gradle_version}"
        if self.gradle_distribution_url:
            manual_hint += f" --gradle-distribution-url {self.gradle_distribution_url}"

        import tempfile
        scratch = Path(tempfile.mkdtemp(prefix='gradleInit-wrapper-'))
        try:
            # Minimal valid project: an empty settings file is all Gradle needs.
            write_text_lf(scratch / 'settings.gradle.kts', '')

            # --no-daemon: a one-shot task; nothing to warm up and no stale
            # daemon state to worry about. --quiet: errors only.
            cmd_list = ['gradle', 'wrapper', '--gradle-version', gradle_version,
                        '--no-daemon', '--quiet']
            if self.gradle_distribution_url:
                cmd_list += ['--gradle-distribution-url', self.gradle_distribution_url]

            print_info(f"Executing: {' '.join(cmd_list)}")
            print_info(f"Scratch directory: {scratch}")
            if IS_WINDOWS:
                result = subprocess.run(' '.join(cmd_list), cwd=scratch, capture_output=True,
                                        text=True, timeout=180, shell=True)
            else:
                result = subprocess.run(cmd_list, cwd=scratch, capture_output=True,
                                        text=True, timeout=180)

            if result.stdout and result.stdout.strip():
                for line in result.stdout.strip().split('\n'):
                    print(f"  {line}")
            if result.returncode != 0:
                if result.stderr and result.stderr.strip():
                    print_info("Error output:")
                    for line in result.stderr.strip().split('\n'):
                        print(f"  {line}")
                print_warning("Gradle wrapper generation failed")
                print_info(f"  You can run manually in the project: {manual_hint}")
                return

            wrapper_files = ['gradlew', 'gradlew.bat',
                             'gradle/wrapper/gradle-wrapper.jar',
                             'gradle/wrapper/gradle-wrapper.properties']
            missing = [f for f in wrapper_files if not (scratch / f).exists()]
            if missing:
                print_warning(f"Gradle wrapper incomplete, missing: {', '.join(missing)}")
                print_info(f"  You can run manually in the project: {manual_hint}")
                return

            for rel in wrapper_files:
                src = scratch / rel
                dst = self.target_path / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            # gradlew must be executable on POSIX; git tracks the mode bit.
            try:
                os.chmod(self.target_path / 'gradlew', 0o755)
            except OSError:
                pass
            print_success(f"Gradle Wrapper {gradle_version} generated")

        except FileNotFoundError as e:
            print_warning(f"Gradle not found in PATH: {e}")
            print_info("  Install Gradle: https://gradle.org/install/")
            print_info(f"  Or run manually in the project: {manual_hint}")
        except subprocess.TimeoutExpired:
            print_warning("Gradle wrapper generation timed out (180s)")
            print_info(f"  You can run manually in the project: {manual_hint}")
        except Exception as e:
            print_warning(f"Unexpected error during wrapper generation: {e}")
            print_info(f"  You can run manually in the project: {manual_hint}")
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


# ============================================================================
# Subproject Generator (for adding subprojects to existing multi-module projects)
# ============================================================================

class SubprojectGenerator:
    """
    Generate a subproject within an existing multi-module Gradle project.

    Unlike ProjectGenerator, this:
    - Skips files defined in subproject_mode.skip
    - Uses alternative build file (build.gradle.kts.subproject)
    - Merges versions into root libs.versions.toml
    - Updates settings.gradle.kts with include()
    - Only runs git add (no commit)
    """

    def __init__(self,
                 template_path: Path,
                 template_metadata: TemplateMetadata,
                 context: Dict[str, Any],
                 root_path: Path,
                 subproject_name: str):
        """
        Initialize subproject generator.

        Args:
            template_path: Path to template directory
            template_metadata: Template metadata with subproject_mode config
            context: Rendering context
            root_path: Root project path (where settings.gradle.kts is)
            subproject_name: Name of the subproject directory
        """
        self.template_path = template_path
        self.template_metadata = template_metadata
        # Template argument defaults (TEMPLATE.md), applied here so a context
        # assembled without the ContextBuilder (tests, scripted use) still has
        # every variable the templates reference (e.g. enable_kover=true).
        if template_metadata is not None:
            try:
                for arg in template_metadata.get_arguments():
                    if arg.context_key not in context:
                        context[arg.context_key] = arg.default if arg.default is not None else ""
            except Exception:
                pass
        # group_path / package / package_path: the subproject package is the root
        # group plus a suffix from the subproject name (fileact-connector ->
        # ch.acme.fileact.connector), so modules never share a package.
        apply_package_context(context, subproject_name)
        self.context = context
        self.root_path = root_path
        self.subproject_name = subproject_name
        self.target_path = root_path / subproject_name
        self.jinja_env = setup_jinja2_environment(template_path, context)

        # Get subproject_mode config
        self.subproject_config = template_metadata.metadata.get('subproject_mode', {})
        self.skip_patterns = set(self.subproject_config.get('skip', []))
        self.build_file = self.subproject_config.get('build_file')
        self.merge_versions_file = self.subproject_config.get('merge_versions')

    def generate(self) -> bool:
        """
        Generate subproject.

        Returns:
            True if successful
        """
        try:
            # Check if subproject_mode is supported
            if not self.subproject_config:
                print_error(f"Template does not support subproject mode")
                return False

            # Check if target already exists
            if self.target_path.exists():
                print_error(f"Directory already exists: {self.target_path}")
                return False

            # Create target directory
            self.target_path.mkdir(parents=True, exist_ok=True)

            print_info("Processing template files...")

            # Process template files (with skip logic)
            self._process_directory(self.template_path, self.target_path)

            # Handle alternative build file
            if self.build_file:
                self._process_build_file()

            # Merge versions if specified
            if self.merge_versions_file:
                self._merge_versions()

            # Update settings.gradle.kts
            self._update_settings()

            # Root README: list the module in the project structure block
            self._update_readme_structure()

            # Git add
            self._git_add()

            print_success(f"Subproject '{self.subproject_name}' added")
            print_info("Run 'git status' to review, then commit when ready")

            return True

        except Exception as e:
            print_error(f"Failed to create subproject: {e}")
            import traceback
            traceback.print_exc()
            return False

    def _should_skip(self, rel_path: str) -> bool:
        """Check if file/directory should be skipped"""
        for pattern in self.skip_patterns:
            if pattern.endswith('/'):
                # Directory pattern
                if rel_path.startswith(pattern) or rel_path + '/' == pattern:
                    return True
            else:
                # File pattern
                if rel_path == pattern or Path(rel_path).name == pattern:
                    return True
        return False

    def _process_directory(self, source_dir: Path, target_dir: Path):
        """Process directory recursively"""
        for item in source_dir.iterdir():
            rel_path = str(item.relative_to(self.template_path))

            # Skip patterns
            if self._should_skip(rel_path):
                continue

            # Skip TEMPLATE.md and build file alternative
            if item.name in ('TEMPLATE.md', self.build_file):
                continue

            # Skip original build.gradle.kts if we have an alternative
            if item.name == 'build.gradle.kts' and self.build_file:
                continue

            # Skip .subproject files
            if item.name.endswith('.subproject'):
                continue

            # Skip raw_copy files that are in skip list
            raw_copy = self.template_metadata.get_raw_copy_files()
            if item.name in raw_copy and self._should_skip(item.name):
                continue

            # Render template variables in the name (e.g. {{ package_path }} for
            # Java package directories), like ProjectGenerator does for init.
            try:
                rendered_name = self.jinja_env.from_string(item.name).render(**self.context)
            except jinja2.TemplateError:
                rendered_name = item.name
            target_item = target_dir / rendered_name

            if item.is_dir():
                target_item.mkdir(parents=True, exist_ok=True)
                self._process_directory(item, target_item)
            else:
                self._process_file(item, target_item)

    def _process_file(self, source_file: Path, target_file: Path):
        """Process single file"""
        target_file.parent.mkdir(parents=True, exist_ok=True)

        # Handle .raw suffix
        if source_file.name.endswith('.raw'):
            # Copy without processing, remove .raw suffix
            actual_target = target_file.parent / target_file.name[:-4]
            shutil.copy2(source_file, actual_target)
            rel_path = source_file.relative_to(self.template_path)
            print_info(f"  [OK] {rel_path} (raw)")
            return

        # Check for raw copy from metadata
        raw_copy = self.template_metadata.get_raw_copy_files()
        if source_file.name in raw_copy:
            shutil.copy2(source_file, target_file)
            rel_path = source_file.relative_to(self.template_path)
            print_info(f"  [OK] {rel_path} (raw)")
            return

        # Render template
        try:
            if self.template_metadata:
                compiled_content = self.template_metadata.compile_template_file(source_file)
                template = self.jinja_env.from_string(compiled_content)
            else:
                rel_path = str(source_file.relative_to(self.template_path)).replace('\\', '/')
                template = self.jinja_env.get_template(rel_path)

            content = template.render(**self.context)
            write_text_lf(target_file, content)

            # Log the rendered path, not the template path with placeholders.
            try:
                shown = target_file.relative_to(self.target_path)
            except ValueError:
                shown = source_file.relative_to(self.template_path)
            print_info(f"  [OK] {shown}")

        except Exception as e:
            print_error(f"Error rendering {source_file.name}: {e}")
            raise

    def _process_build_file(self):
        """Process alternative build file"""
        source_file = self.template_path / self.build_file
        target_file = self.target_path / 'build.gradle.kts'

        if not source_file.exists():
            print_warning(f"Build file not found: {self.build_file}")
            return

        try:
            compiled_content = self.template_metadata.compile_template_file(source_file)
            template = self.jinja_env.from_string(compiled_content)
            content = template.render(**self.context)
            write_text_lf(target_file, content)
            print_info(f"  [OK] build.gradle.kts (from {self.build_file})")
        except Exception as e:
            print_error(f"Error rendering {self.build_file}: {e}")
            raise

    def _merge_versions(self):
        """Merge template versions into root libs.versions.toml"""
        template_versions = self.template_path / self.merge_versions_file
        root_versions = self.root_path / 'gradle' / 'libs.versions.toml'

        if not template_versions.exists():
            print_warning(f"Template versions file not found: {self.merge_versions_file}")
            return

        if not root_versions.exists():
            print_warning("Root libs.versions.toml not found")
            return

        try:
            # Read and RENDER template content (resolve {{ variables }})
            template_raw = template_versions.read_text(encoding='utf-8')

            # Compile template to remove hints, then render
            if self.template_metadata:
                # Remove inline hints using the pattern directly
                import re
                ENHANCED_PATTERN = re.compile(
                    r'\{\{\s*@@'
                    r'(\d+)?'           # sort order (optional)
                    r'\|?'              # separator
                    r'(?:\(([^)]*)\))?'  # regex pattern (optional)
                    r'\|?'              # separator
                    r'([^=@]*)?'        # help text (optional)
                    r'(?:=([^@]*))?'    # default value (optional)
                    r'@@'
                    r'(\w+)'            # variable name
                    r'\s*\}\}',
                    re.DOTALL
                )

                def replace_enhanced(match):
                    var_name = match.group(5)  # variable name is group 5
                    return '{{ ' + var_name + ' }}'

                compiled = ENHANCED_PATTERN.sub(replace_enhanced, template_raw)

                # Render Jinja2 variables
                jinja_template = self.jinja_env.from_string(compiled)
                template_content = jinja_template.render(**self.context)
            else:
                template_content = template_raw

            root_content = root_versions.read_text(encoding='utf-8')

            # Simple merge: find new entries and append
            merged = self._merge_toml_content(root_content, template_content)

            if merged != root_content:
                write_text_lf(root_versions, merged)
                print_info("  [OK] Merged versions into gradle/libs.versions.toml")
            else:
                print_info("  [--] No new versions to merge")

        except Exception as e:
            print_warning(f"Could not merge versions: {e}")

    def _merge_toml_content(self, root: str, template: str) -> str:
        """
        Merge TOML content (simple implementation).

        Adds entries from template that don't exist in root.
        Preserves comments above each entry.
        """
        # Parse into sections, preserving comments
        def parse_sections(content: str) -> Dict[str, Dict[str, Tuple[str, List[str]]]]:
            """Returns {section: {key: (line, [preceding_comments])}}"""
            sections = {}
            current_section = None
            pending_comments = []

            for line in content.split('\n'):
                stripped = line.strip()
                if stripped.startswith('[') and stripped.endswith(']'):
                    current_section = stripped[1:-1]
                    sections[current_section] = {}
                    pending_comments = []
                elif stripped.startswith('#'):
                    pending_comments.append(line)
                elif '=' in stripped and current_section:
                    key = stripped.split('=')[0].strip()
                    sections[current_section][key] = (line, pending_comments.copy())
                    pending_comments = []
                elif stripped == '':
                    # Empty line resets comments (only for versions section)
                    if current_section == 'versions':
                        pending_comments = []
            return sections

        root_sections = parse_sections(root)
        template_sections = parse_sections(template)

        # Find new entries with their comments
        additions = {}
        for section, entries in template_sections.items():
            if section not in additions:
                additions[section] = []
            for key, (line, comments) in entries.items():
                if section not in root_sections or key not in root_sections[section]:
                    additions[section].append((line, comments))

        # Append new entries to root
        result = root.rstrip()
        for section, entries in additions.items():
            if entries:
                # Find or create section
                section_header = f'[{section}]'
                if section_header in result:
                    # Append to existing section
                    lines = result.split('\n')
                    new_lines = []
                    in_section = False
                    added = False
                    for i, line in enumerate(lines):
                        new_lines.append(line)
                        if line.strip() == section_header:
                            in_section = True
                        elif in_section and (line.startswith('[') or i == len(lines) - 1):
                            # End of section, insert entries
                            if not added:
                                for entry_line, comments in entries:
                                    for comment in comments:
                                        new_lines.insert(-1, comment)
                                    new_lines.insert(-1, entry_line)
                                added = True
                            in_section = False
                    if not added:
                        for entry_line, comments in entries:
                            for comment in comments:
                                new_lines.append(comment)
                            new_lines.append(entry_line)
                    result = '\n'.join(new_lines)
                else:
                    # Create new section
                    result += f'\n\n{section_header}\n'
                    for entry_line, comments in entries:
                        for comment in comments:
                            result += f'{comment}\n'
                        result += f'{entry_line}\n'

        # Always end the catalog with exactly one newline (the rstrip above
        # drops it when entries are appended to an existing section).
        return result.rstrip('\n') + '\n'

    def _update_settings(self):
        """Update settings.gradle.kts with include()"""
        settings_file = self.root_path / 'settings.gradle.kts'

        if not settings_file.exists():
            print_warning("settings.gradle.kts not found")
            return

        content = settings_file.read_text(encoding='utf-8')
        include_line = f'include("{self.subproject_name}")'

        if include_line in content:
            print_info(f"  [--] {self.subproject_name} already in settings.gradle.kts")
            return

        # Add include at end of file
        if not content.endswith('\n'):
            content += '\n'
        content += f'{include_line}\n'

        write_text_lf(settings_file, content)
        print_info(f"  [OK] Added include(\"{self.subproject_name}\") to settings.gradle.kts")

    def _update_readme_structure(self):
        """
        Add the subproject to the project-structure code block of the root
        README (the fenced block that starts with '<root>/'). The block is the
        first thing a reader looks at, and a root README that lists buildSrc
        but not the modules is wrong from the first 'subproject' on.
        """
        readme = self.root_path / 'README.md'
        if not readme.is_file():
            return
        try:
            text = readme.read_text(encoding='utf-8')
        except OSError:
            return
        root_name = self.root_path.name
        block_re = re.compile(r'(```\n' + re.escape(root_name) + r'/\n)(.*?)(```)', re.DOTALL)
        match = block_re.search(text)
        if not match:
            return
        body = match.group(2)
        entry = f'  {self.subproject_name}/'
        if any(line.rstrip().startswith(entry) for line in body.splitlines()):
            return
        try:
            kind = self.template_metadata.metadata.get('name') or self.template_path.name
        except Exception:
            kind = self.template_path.name
        line = f'{entry:<27}# {kind} (subproject)\n'
        if not body.endswith('\n'):
            body += '\n'
        new_text = text[:match.start(2)] + body + line + text[match.start(3):]
        write_text_lf(readme, new_text)
        print_info(f"  [OK] Added {self.subproject_name}/ to the project structure in README.md")

    def _git_add(self):
        """Run git add"""
        try:
            # Check if in git repo
            result = subprocess.run(
                ['git', 'rev-parse', '--is-inside-work-tree'],
                cwd=self.root_path,
                capture_output=True,
                text=True
            )

            if result.returncode != 0:
                print_info("Not in a git repository - skipping git add")
                return

            # Git add
            subprocess.run(
                ['git', 'add', '.'],
                cwd=self.root_path,
                capture_output=True,
                text=True
            )
            print_info("  [OK] git add .")

        except FileNotFoundError:
            print_info("Git not available - skipping git add")


# ============================================================================
# Helper Function - Load Configuration
# ============================================================================

def load_config(config_file: Path) -> Dict[str, Any]:
    """
    Load configuration from .gradleInit file

    Args:
        config_file: Path to config file

    Returns:
        Configuration dictionary
    """
    if not config_file.exists():
        return {}

    try:
        config_text = config_file.read_text()
        return toml.loads(config_text)
    except Exception as e:
        print_warning(f"Failed to load config: {e}")
        return {}


# ============================================================================
# Command Handlers
# ============================================================================

def handle_templates_command(args: argparse.Namespace,
                             repo_manager: TemplateRepositoryManager) -> int:
    """Handle templates command"""

    if args.list:
        print_header("Available Templates")

        templates = repo_manager.list_all_templates()

        if not templates:
            print("No templates found.")
            print()
            print_info("To install templates:")
            print()
            print("  Option 1 - From Git (enables updates):")
            print("    gradleInit templates --update")
            print()
            print("  Option 2 - From archive (manual):")
            print("    tar -xjf gradleInitTemplates_v004.tar.bz2")
            print("    cp -r gradleInitTemplates/* ~/.gradleInit/templates/official/")
            print()
            return 0

        # Group by repository
        by_repo = {}
        for tmpl in templates:
            repo = tmpl['repository']
            if repo not in by_repo:
                by_repo[repo] = []
            by_repo[repo].append(tmpl)

        for repo_name in sorted(by_repo.keys()):
            print(f"\n{repo_name}:")
            for tmpl in by_repo[repo_name]:
                template_path = Path(tmpl['path'])
                metadata = TemplateMetadata(template_path)

                print(f"  {tmpl['name']:35} {metadata.get_description()}")

                tags = metadata.get_tags()
                if tags:
                    print(f"  {'':35} [{', '.join(tags)}]")

        print()
        return 0

    if args.update:
        print_header("Updating Template Repositories")

        # Check if official templates exist before trying to update
        official_exists = repo_manager.repositories['official'].path.exists()

        if not repo_manager.ensure_official_templates():
            print_error("Failed to clone official templates")
            return 1

        # Only run update if templates existed before (not just cloned)
        if official_exists:
            results = repo_manager.update_all()

            print()
            for repo_name, success in results.items():
                if success:
                    print_success(f"{repo_name} updated")
                else:
                    print_error(f"{repo_name} update failed")
        else:
            print()
            print_success("official templates cloned successfully")

        return 0

    if args.info:
        template_path = repo_manager.find_template(args.info)

        if not template_path:
            print_error(f"Template not found: {args.info}")
            return 1

        metadata = TemplateMetadata(template_path)

        print_header(f"Template: {metadata.get_name()}")
        print(f"Description: {metadata.get_description()}")
        print(f"Version: {metadata.get_version()}")
        print(f"Path: {template_path}")

        tags = metadata.get_tags()
        if tags:
            print(f"Tags: {', '.join(tags)}")

        arguments = metadata.get_arguments()
        if arguments:
            print("\nTemplate-specific arguments:")
            for arg in arguments:
                arg_str = f"  --{arg.name}"
                if arg.type == 'choice':
                    arg_str += f" {{{','.join(arg.choices)}}}"
                elif arg.type != 'boolean':
                    arg_str += f" <{arg.type.upper()}>"

                print(arg_str)
                print(f"      {arg.help}")
                if arg.default is not None:
                    print(f"      (default: {arg.default})")
                print()

        return 0

    if args.add_repo:
        name, url = args.add_repo
        success = repo_manager.add_custom_repository(name, url)
        return 0 if success else 1

    # No args - show help
    print_header("Templates Command")
    print("Manage project templates")
    print()
    print("Usage:")
    print("  gradleInit templates --list          List available templates")
    print("  gradleInit templates --update        Update/clone templates from Git")
    print("  gradleInit templates --info NAME     Show template details")
    print()
    print("Examples:")
    print("  gradleInit templates --list")
    print("  gradleInit templates --update")
    print("  gradleInit templates --info kotlin-single")
    print()
    return 0


def handle_config_command(args: argparse.Namespace, paths: GradleInitPaths) -> int:
    """Handle config command"""

    if args.init:
        paths.ensure_structure()
        print_success(f"Configuration initialized: {paths.base_dir}")
        print_info(f"Config file: {paths.config_file}")
        return 0

    if args.show:
        if not paths.config_file.exists():
            print_error("Configuration file not found")
            print_info("Run: gradleInit.py config --init")
            return 1

        print_header("Configuration")
        print(f"Directory: {paths.base_dir}")
        print(f"Config file: {paths.config_file}")
        print()

        config = toml.loads(paths.config_file.read_text())
        print(toml.dumps(config))

        return 0

    # No args - show help
    print_header("Config Command")
    print("Manage gradleInit configuration")
    print()
    print("Usage:")
    print("  gradleInit config --show      Show current configuration")
    print("  gradleInit config --init      Initialize configuration")
    print()
    print("Configuration file: ~/.gradleInit/config")
    print()
    return 0


# ============================================================================
# Config & Validation Helpers
# ============================================================================

def get_config_default(config: Dict[str, Any], key: str, fallback: Any = None) -> Any:
    """
    Get default value from config with fallback

    Checks in order:
    1. config['defaults'][key]
    2. config['custom'][key]
    3. fallback value

    Args:
        config: Loaded configuration dictionary
        key: Configuration key to look up
        fallback: Fallback value if not found

    Returns:
        Configuration value or fallback
    """
    # Check defaults section
    if 'defaults' in config and key in config['defaults']:
        return config['defaults'][key]

    # Check custom section
    if 'custom' in config and key in config['custom']:
        return config['custom'][key]

    # Return fallback
    return fallback


def validate_value_against_hint(value: str, hint: 'TemplateVariable') -> Tuple[bool, Optional[str]]:
    """
    Validate a value against a template hint's regex pattern

    Args:
        value: Value to validate
        hint: TemplateVariable with regex_pattern

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not hint.regex_pattern:
        return True, None

    try:
        if not re.match(f"^{hint.regex_pattern}$", str(value)):
            error_msg = f"Value '{value}' does not match pattern: {hint.regex_pattern}"
            if hint.help_text:
                error_msg += f"\n  Help: {hint.help_text}"
            if getattr(hint, 'name', '') == 'jdk_version':
                # The hint enforces the modern-JDK policy for new projects. A
                # legacy toolchain (migrations) is a deliberate catalog edit.
                error_msg += ("\n  Legacy toolchain (e.g. 8/11): generate with the default, then in "
                              "gradle/libs.versions.toml set 'jdk' and pin the test stack to the "
                              "last Java-8 line (JUnit 6 requires Java 17): junit = \"5.13.4\", and "
                              "in [libraries] give junit-platform-launcher its own "
                              "version = \"1.13.4\" instead of version.ref = \"junit\" (the JUnit 5 "
                              "platform is versioned 1.x). The build/daemon JDK is independent "
                              "(gradle/gradle-daemon-jvm.properties); make the toolchain JDK "
                              "discoverable via org.gradle.java.installations.fromEnv=JAVA_HOME_8_X64 "
                              "in gradle.properties.")
            return False, error_msg
    except re.error as e:
        # Invalid regex pattern in template
        print_warning(f"Invalid regex pattern in template: {e}")
        return True, None

    return True, None


def prompt_with_validation(prompt_text: str,
                          default: Any,
                          hint: Optional['TemplateVariable'] = None,
                          allow_empty: bool = True,
                          source: str = None) -> str:
    """
    Prompt user for input with validation and re-prompting on error

    Args:
        prompt_text: Text to display to user
        default: Default value if user enters nothing
        hint: Optional TemplateVariable for validation
        allow_empty: Allow empty input (uses default)
        source: Optional source description for default value (e.g., "from config")

    Returns:
        Validated user input or default
    """
    while True:
        # Show prompt with default
        if default is not None:
            full_prompt = f"{prompt_text} [{default}]: "
        else:
            full_prompt = f"{prompt_text}: "

        user_input = input(full_prompt).strip()

        # Handle empty input
        if not user_input:
            if allow_empty and default is not None:
                return str(default)
            elif not allow_empty:
                print_error("Value required")
                continue
            else:
                return user_input

        # Validate against hint if provided
        if hint:
            is_valid, error_msg = validate_value_against_hint(user_input, hint)
            if not is_valid:
                print_error(error_msg)
                if hint.default_value:
                    print_info(f"Press Enter to use default: {hint.default_value}")
                continue

        return user_input


def validate_cli_args_against_template(args: Dict[str, Any],
                                       hints: List['TemplateVariable']) -> Tuple[bool, List[str]]:
    """
    Validate CLI arguments against template hints

    Args:
        args: Dictionary of CLI arguments
        hints: List of TemplateVariable hints from template

    Returns:
        Tuple of (all_valid, list_of_errors)
    """
    errors = []

    for hint in hints:
        # Get value from args using name
        value = args.get(hint.name)

        if value is None:
            continue

        # Validate against regex
        is_valid, error_msg = validate_value_against_hint(value, hint)
        if not is_valid:
            errors.append(f"Argument '--{hint.name}': {error_msg}")

    return len(errors) == 0, errors


# Java/Kotlin keywords that may not appear as a package segment.
_PACKAGE_KEYWORDS = frozenset("""
abstract assert boolean break byte case catch char class const continue default
do double else enum extends final finally float for goto if implements import
instanceof int interface long native new package private protected public return
short static strictfp super switch synchronized this throw throws transient try
void volatile while true false null fun val var object typealias when in is as
""".split())


def module_package_suffix(name: str) -> str:
    """
    Turn a module (subproject) name into a package suffix.

    'fileact-connector' -> 'fileact.connector', 'My_Mod2' -> 'my.mod2',
    '3d-view' -> '_3d.view', 'fun' -> 'fun_'. Every non-alphanumeric run becomes
    a segment boundary, so the hyphenated Gradle project name and the package
    stay recognisably related.
    """
    segments = []
    for raw in re.split(r'[^A-Za-z0-9]+', name):
        if not raw:
            continue
        seg = raw.lower()
        if seg[0].isdigit():
            seg = '_' + seg
        if seg in _PACKAGE_KEYWORDS:
            seg += '_'
        segments.append(seg)
    return '.'.join(segments)


def apply_package_context(context: Dict[str, Any], subproject_name: Optional[str] = None) -> None:
    """
    Derive the package variables from the group.

    group_path:   slash form of the group (src/main/java/{{ group_path }}/...).
    package:      the Java/Kotlin package of the generated sources. For 'init'
                  it is the group itself; for 'subproject' it is the root group
                  plus a suffix from the subproject name, so two modules in one
                  multiproject never share a package (two ApplicationKt in
                  ch.acme.app). An explicit 'package' (--config package=...)
                  is kept as given.
    package_path: slash form of the package, for template paths.

    A Jinja filter would need '|' in the template path, which is an illegal
    file-name character on Windows, hence precomputed variables.
    """
    group = str(context.get('group', '') or '')
    context['group_path'] = group.replace('.', '/')
    if not context.get('package'):
        if subproject_name:
            suffix = module_package_suffix(subproject_name)
            context['package'] = '.'.join(part for part in (group, suffix) if part)
        else:
            context['package'] = group
    context['package_path'] = str(context['package']).replace('.', '/')


SERVER_PORT_RES = (
    # Ktor application.yaml:  port: 8080   (under ktor.deployment)
    re.compile(r'^\s*port:\s*"?(\d{2,5})"?\s*$', re.MULTILINE),
    # Spring Boot application.properties / .yaml: server.port=8080 / port: 8080
    re.compile(r'^\s*server\.port\s*=\s*(\d{2,5})\s*$', re.MULTILINE),
)


def used_server_ports(root_path: Path) -> List[int]:
    """
    Ports already taken by services in a multiproject, read from the modules'
    main resources (Ktor application.yaml, Spring Boot application.properties
    and application.yaml). Build output and the root itself are ignored.
    """
    ports: List[int] = []
    for name in ('application.yaml', 'application.yml', 'application.properties'):
        for cfg in root_path.glob(f'*/src/main/resources/{name}'):
            try:
                text = cfg.read_text(encoding='utf-8')
            except OSError:
                continue
            for pattern in SERVER_PORT_RES:
                ports.extend(int(m) for m in pattern.findall(text))
    return sorted(set(ports))


def next_free_server_port(root_path: Path, default: int = 8080) -> int:
    """
    The port for a new service module: the default when no module listens yet,
    otherwise one above the highest port in use (8080, 8081, ...). Two Ktor
    modules generated into one root must not both claim 8080.
    """
    used = used_server_ports(root_path)
    return max(used) + 1 if used else default


MIT_LICENSE_TEXT = """MIT License

Copyright (c) {year} {holder}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

# Licenses whose full text is too long to embed: LICENSE gets the SPDX
# identifier and the canonical URL, and the user is told to replace it.
LICENSE_URLS = {
    'Apache-2.0': 'https://www.apache.org/licenses/LICENSE-2.0.txt',
    'GPL-3.0': 'https://www.gnu.org/licenses/gpl-3.0.txt',
}


def write_license_file(target_path: Path, context: Dict[str, Any]) -> Optional[Path]:
    """
    Write LICENSE for the license in the context (config custom.license or
    --license). The README badge links to LICENSE, so the file must exist
    whenever the badge is rendered: MIT gets the full text, Apache-2.0 and
    GPL-3.0 a placeholder with the canonical URL, Proprietary and an empty
    value get no file (the templates render no badge then). An existing
    LICENSE (from the template) is left alone.
    """
    license_id = str(context.get('license', '') or '').strip()
    if not license_id or license_id.lower() == 'proprietary':
        return None
    target = target_path / 'LICENSE'
    if target.exists():
        return target
    holder = (context.get('company') or context.get('author') or '').strip() or 'the authors'
    year = context.get('year') or datetime.now().year
    if license_id == 'MIT':
        write_text_lf(target, MIT_LICENSE_TEXT.format(year=year, holder=holder))
    elif license_id in LICENSE_URLS:
        write_text_lf(target, (
            f"SPDX-License-Identifier: {license_id}\n"
            f"Copyright (c) {year} {holder}\n\n"
            f"Replace this file with the full license text from\n"
            f"{LICENSE_URLS[license_id]}\n"))
        print_warning(f"LICENSE is a placeholder for {license_id}: replace it with the full text")
    else:
        write_text_lf(target, f"SPDX-License-Identifier: {license_id}\n"
                              f"Copyright (c) {year} {holder}\n")
    return target


# README badges whose value mirrors a catalog alias (or the wrapper for Gradle):
# label in the shields.io URL -> (catalog alias, badge colour). The colour is
# part of the match so only the generated badges are touched.
README_BADGES = {
    'Kotlin': ('kotlin', '7F52FF'),
    'JDK': ('jdk', 'ED8B00'),
    'Gradle': ('gradle', '02303A'),
    'Ktor': ('ktor', '087CFA'),
    'JavaFX': ('javafx', '007396'),
    'Spring%20Boot': ('spring-boot', '6DB33F'),
}
CATALOG_VERSION_LINE_RE = re.compile(r'^([A-Za-z][\w-]*)\s*=\s*"([^"]*)"\s*$', re.MULTILINE)


def catalog_versions(catalog_path: Path) -> Dict[str, str]:
    """Return alias -> version from the [versions] section of a catalog."""
    try:
        text = catalog_path.read_text(encoding='utf-8')
    except OSError:
        return {}
    section = text.split('[libraries]', 1)[0].split('[plugins]', 1)[0]
    if '[versions]' in section:
        section = section.split('[versions]', 1)[1]
    return {m.group(1): m.group(2) for m in CATALOG_VERSION_LINE_RE.finditer(section)}


def sync_readme_badges(project_root: Path) -> List[str]:
    """
    Rewrite the version badges in README.md from the project's own catalog
    and wrapper. The badges are rendered once at 'init' from the tool
    defaults; 'versions --update' changes the catalog afterwards and the
    README used to keep the old number (Kotlin 2.4.20 badge next to a 2.5.0
    catalog). Returns the list of changes made.
    """
    readme = project_root / 'README.md'
    if not readme.is_file():
        return []
    values = catalog_versions(project_root / 'gradle' / 'libs.versions.toml')
    wrapper = project_root / 'gradle' / 'wrapper' / 'gradle-wrapper.properties'
    if wrapper.is_file():
        try:
            gradle = _extract_gradle_version(wrapper.read_text(encoding='utf-8'))
        except Exception:
            gradle = None
        if gradle:
            values['gradle'] = gradle
    text = readme.read_text(encoding='utf-8')
    changes: List[str] = []
    for label, (alias, colour) in README_BADGES.items():
        target = values.get(alias)
        if not target:
            continue
        pattern = re.compile(r'(badge/' + re.escape(label) + r'-)([^-]*)(-' + colour + r')')

        def replace(match, target=target, label=label):
            if match.group(2) != target:
                changes.append(f"{label.replace('%20', ' ')} badge: '{match.group(2)}' -> {target}")
            return match.group(1) + target + match.group(3)

        text = pattern.sub(replace, text)
    if changes:
        write_text_lf(readme, text)
    return changes


def detect_root_group(root_path: Path) -> Optional[str]:
    """
    Read the Maven group of a multiproject from its build logic.

    The multiproject templates set ``group = "..."`` in the buildSrc convention
    plugins (java-common-conventions first, kotlin-common-conventions in older
    roots); a plain root build file is checked last. Returns None when no
    literal group assignment is found.
    """
    candidates = [
        root_path / 'buildSrc' / 'src' / 'main' / 'kotlin' / 'java-common-conventions.gradle.kts',
        root_path / 'buildSrc' / 'src' / 'main' / 'kotlin' / 'kotlin-common-conventions.gradle.kts',
        root_path / 'build.gradle.kts',
    ]
    pattern = re.compile(r'^\s*group\s*=\s*"([A-Za-z_][\w.]*)"', re.MULTILINE)
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            match = pattern.search(candidate.read_text(encoding='utf-8'))
        except OSError:
            continue
        if match:
            return match.group(1)
    return None


def find_gradle_root(start_path: Path = None) -> Optional[Path]:
    """
    Find the root of a Gradle project by looking for settings.gradle.kts.

    Args:
        start_path: Starting directory (defaults to current directory)

    Returns:
        Path to project root, or None if not found
    """
    if start_path is None:
        start_path = Path.cwd()

    current = start_path.resolve()

    while current != current.parent:
        settings = current / 'settings.gradle.kts'
        if settings.exists():
            return current
        current = current.parent

    return None


def normalize_version_policy(value: Optional[str]) -> Optional[str]:
    """Normalize a --version_policy value to an '@'-prefixed catalog policy token.

    Accepts friendly words (pin, latest, minor, patch) and bare tokens (with or
    without '@'). Returns the normalized '@...' token, or None if the value is
    not a valid constraint. Valid: @pin, @*, @^, @~, @^1.2.3, @~1.2.3,
    @>=1.0.0, @<2.0.0, @1.x, ...
    """
    if value is None:
        return None
    v = value.strip()
    if not v:
        return None
    v = {'pin': '@pin', 'latest': '@*', 'minor': '@^', 'patch': '@~'}.get(v.lower(), v)
    if not v.startswith('@'):
        v = '@' + v
    ctype, _ = VersionConstraintChecker.parse_constraint(v[1:])
    return v if ctype != 'unknown' else None


def resolve_version_policy(args: argparse.Namespace) -> Optional[str]:
    """Resolve the effective version policy with precedence:
    explicit --version_policy > --latest (@*) > default (@pin).

    Returns the '@...' token, or None if an explicit value was invalid.
    """
    raw = getattr(args, 'version_policy', None)
    if raw:
        return normalize_version_policy(raw)
    return '@*' if getattr(args, 'latest', False) else '@pin'


def handle_init_command(args: argparse.Namespace,
                        paths: GradleInitPaths,
                        repo_manager: TemplateRepositoryManager) -> int:
    """Handle init command - Create project from template"""

    # Validate required arguments
    if not args.project_name:
        if args.interactive:
            # Interactive mode - prompt for project name
            args.project_name = input("Project name: ").strip()
            if not args.project_name:
                print_error("Project name required")
                return 1
        else:
            # Show helpful usage information instead of just error
            print_header("Init Command")
            print()
            print("Initialize a new Gradle/Kotlin project from template")
            print()
            print("Usage:")
            print("  gradleInit init PROJECT_NAME --template TEMPLATE [OPTIONS]")
            print()
            print("Required:")
            print("  PROJECT_NAME              Name of the project to create")
            print("  --template TEMPLATE       Template name (kotlin-single, java-single, etc.),")
            print("                            a local template directory (contains TEMPLATE.md)")
            print("                            or a Git URL")
            print()
            print("Options:")
            print("  --group GROUP             Group ID (default: com.example)")
            print("  --project-version VER     Project version (default: 1.0.0)")
            print("  --gradle-version VER      Gradle version to use (or 'latest')")
            print("  --kotlin-version VER      Kotlin version to use")
            print("  --jdk-version VER         JDK version (e.g. 24, 25)")
            print("  --version_policy POLICY   Catalog update policy: @pin (default), @*, @^,")
            print("                            @~, or a range like @>=1.0.0")
            print("  --latest                  Shortcut for --version_policy @* (track newest)")
            print("  --config KEY=VALUE        Set template configuration")
            print("  --dry-run                 Show what would be created, change nothing")
            print("  --interactive             Interactive mode with prompts")
            print("  --no-interactive          Non-interactive mode (default)")
            print()
            print("Examples:")
            print("  gradleInit init myApp --template kotlin-single")
            print("  gradleInit init myApp --template kotlin-single --group com.example")
            print("  gradleInit init myApp --template springboot --gradle-version 9.3.1")
            print("  gradleInit init myApp --template /c/devl/gradleInitTemplates/java-single")
            print("  gradleInit init myApp --interactive")
            print()
            print("List available templates:")
            print("  gradleInit templates --list")
            return 1

    if not args.template:
        if args.interactive:
            # Show available templates
            templates = repo_manager.list_all_templates()
            if not templates:
                print_error("No templates available")
                print_info("Run: gradleInit.py templates --update")
                return 1

            print_info("Available templates:")
            for i, tmpl in enumerate(templates, 1):
                metadata = TemplateMetadata(Path(tmpl['path']))
                print(f"  {i}. {tmpl['name']:20} - {metadata.get_description()}")

            print()
            choice = input(f"Select template (1-{len(templates)}): ").strip()
            try:
                idx = int(choice) - 1
                if 0 <= idx < len(templates):
                    args.template = templates[idx]['name']
                else:
                    print_error("Invalid selection")
                    return 1
            except ValueError:
                # Try as template name
                args.template = choice
        else:
            # Show helpful message for missing template
            print_header("Init Command")
            print()
            print("Template required")
            print()
            print("Usage:")
            print("  gradleInit init PROJECT_NAME --template TEMPLATE")
            print()
            print("Examples:")
            print("  gradleInit init myApp --template kotlin-single")
            print("  gradleInit init myApp --template springboot")
            print()
            print("List available templates:")
            print("  gradleInit templates --list")
            print()
            print("Or use interactive mode:")
            print("  gradleInit init myApp --interactive")
            return 1

    # Load config BEFORE interactive prompts so we can use config defaults
    config = load_config(paths.config_file)

    # Find and load template early if provided (needed for template-aware help and validation)
    template_path = None
    metadata = None
    if args.template:
        template_path = repo_manager.find_template(args.template)
        if template_path:
            metadata = TemplateMetadata(template_path, paths.compiled_templates)

    # Template-aware help
    if args.help:
        # If template is loaded, show template-specific help
        if metadata:
            template_name = metadata.get_name()
            template_desc = metadata.metadata.get('description', '')
            template_version = metadata.metadata.get('version', '')
            template_help = metadata.metadata.get('help', '')

            print_header(f"{template_name} Template")
            if template_desc:
                print(f"{template_desc}")
            if template_version:
                print(f"Version: {template_version}")
            print()

            # Show custom help text from TEMPLATE.md if available
            if template_help:
                print(template_help.strip())
                print()

            # Show arguments/options
            template_args = metadata.get_arguments()
            if template_args:
                print("Options:")
                for arg in template_args:
                    required_str = " (required)" if arg.required else ""
                    default_str = f" [default: {arg.default}]" if arg.default is not None and not arg.required else ""
                    type_hint = f" <{arg.type}>" if arg.type and arg.type != 'string' else ""

                    if arg.type == 'boolean':
                        print(f"  --config {arg.name}=true|false")
                    else:
                        print(f"  --{arg.name}{type_hint}")
                    print(f"      {arg.help}{required_str}{default_str}")
                print()

            # Common options that apply regardless of template
            print("Common options:")
            print("  --group GROUP             Maven group ID")
            print("  --project-version VERSION Project version")
            print("  --gradle-version VERSION  Gradle version (or 'latest')")
            print("  --kotlin-version VERSION  Kotlin version")
            print("  --jdk-version VERSION     JDK version")
            print("  --latest                  Shortcut for --version_policy @* (track newest)")
            print("  --dry-run                 Show what would be created, change nothing")
            print("  --interactive, -i         Prompt for missing values")
            print()

            # Show requirements if any
            requirements = metadata.metadata.get('requirements', {})
            if requirements:
                print("Requirements:")
                for key, value in requirements.items():
                    print(f"  {key}: {value}")
                print()
        else:
            # Generic help without template
            print_header("Init Command Help")
            print("Create a new project from a template")
            print()
            print("Usage:")
            print("  gradleInit init PROJECT_NAME --template TEMPLATE [OPTIONS]")
            print()
            print("Required Arguments:")
            print("  PROJECT_NAME              Name of the project to create")
            print("  --template TEMPLATE       Template to use (name or URL)")
            print()
            print("Optional Arguments:")
            print("  --group GROUP             Maven group ID (e.g., com.example)")
            print("  --project-version VERSION Project version (e.g., 0.1.0)")
            print("  --gradle-version VERSION  Gradle version (or 'latest')")
            print("  --kotlin-version VERSION  Kotlin version")
            print("  --jdk-version VERSION     JDK version")
            print("  --version_policy POLICY   Catalog update policy: @pin (default), @*, @^,")
            print("                            @~, or a range like @>=1.0.0")
            print("  --latest                  Shortcut for --version_policy @* (track newest)")
            print("  --config KEY=VALUE        Set template configuration")
            print("  --dry-run                 Show what would be created, change nothing")
            print("  --interactive, -i         Prompt for missing values")
            print()
            print("Available Templates:")
            print("  kotlin-single      Simple single-module Kotlin project")
            print("  kotlin-multi       Multi-module Kotlin project with buildSrc")
            print("  ktor               Ktor web server application")
            print("  springboot         Spring Boot application")
            print("  kotlin-javaFX      JavaFX desktop application")
            print("  multiproject-root  Root structure for multi-module projects")
            print()
            print("Examples:")
            print("  gradleInit init my-app --template kotlin-single")
            print("  gradleInit init my-app --template kotlin-single --group com.mycompany")
            print("  gradleInit init my-app --template kotlin-single --config enable_clikt=true")
            print()
            print("Use --template <name> -h for template-specific help.")
            print()
        return 0

    # Interactive mode - prompt for missing values with config-aware defaults
    if args.interactive:
        # Get hints for validation if template is loaded
        hints_map = {}
        if metadata:
            for hint in metadata.get_template_hints():
                hints_map[hint.name] = hint

        # Prompt for group with config default
        if not args.group:
            default_group = get_config_default(config, 'group', 'com.example')
            hint = hints_map.get('group')
            source = "from config" if ('defaults' in config and 'group' in config['defaults']) else "fallback"
            args.group = prompt_with_validation("Group ID", default_group, hint, source=source)

        # Prompt for version with config default
        if not args.project_version:
            default_version = get_config_default(config, 'version', '0.1.0')
            hint = hints_map.get('version')
            source = "from config" if ('defaults' in config and 'version' in config['defaults']) else "fallback"
            args.project_version = prompt_with_validation("Version", default_version, hint, source=source)

        # Prompt for gradle_version if not set
        if not args.gradle_version:
            print()
            print_info(f"Gradle version selection:")
            print(f"  1. Use default ({DEFAULT_GRADLE_VERSION})")
            print(f"  2. Select from list")
            print(f"  3. Enter version manually")
            choice = input("Choice [1]: ").strip() or "1"

            if choice == "2":
                args.gradle_version = select_gradle_version_interactive()
            elif choice == "3":
                default_gradle = get_config_default(config, 'gradle_version', DEFAULT_GRADLE_VERSION)
                args.gradle_version = input(f"Gradle version [{default_gradle}]: ").strip() or default_gradle
            # else: use default (will be set later)

        # Prompt for any other template-specific variables with hints
        if metadata:
            for hint in sorted(hints_map.values(), key=lambda h: h.sort_order):
                # Skip already handled variables
                if hint.name in ['group', 'version', 'project_name', 'gradle_version', 'kotlin_version']:
                    continue

                # Check if CLI arg exists for this hint
                cli_value = getattr(args, hint.name, None)
                if cli_value is None:
                    # Get default from config or hint
                    default_value = get_config_default(config, hint.name, hint.default_value)
                    # Prompt for value (all variables are optional, allow empty input)
                    prompted_value = prompt_with_validation(
                        hint.help_text or hint.name,
                        default_value,
                        hint,
                        allow_empty=True  # All variables are optional
                    )
                    setattr(args, hint.name, prompted_value if prompted_value else default_value)

    # Find template if not already loaded
    if not template_path:
        template_path = repo_manager.find_template(args.template)

    if not template_path:
        print_error(f"Template not found: {args.template}")
        print_info("Run: gradleInit.py templates --list")
        return 1

    # Load template metadata if not already loaded
    if not metadata:
        metadata = TemplateMetadata(template_path, paths.compiled_templates)

    # CLI Validation - validate all CLI args against template hints
    if not args.interactive:
        # Only validate in non-interactive mode (interactive mode validates during prompts)
        hints = metadata.get_template_hints()
        if hints:
            cli_args_dict = vars(args)
            is_valid, errors = validate_cli_args_against_template(cli_args_dict, hints)
            if not is_valid:
                print_error("Validation errors:")
                for error in errors:
                    print(f"  - {error}")
                print()
                print_info("Run with --help to see valid values")
                return 1

    # Display project info
    print_header(f"Creating Project: {args.project_name}")
    print_info(f"Template: {args.template}")
    print_info(f"Template path: {template_path}")
    print()

    try:
        # Validate requirements
        requirements = metadata.get_requirements()
        if requirements:
            print_info("Template requirements:")
            for req_name, req_version in requirements.items():
                print(f"  * {req_name}: {req_version}")
            print()

        # Handle Gradle version selection
        gradle_version = None

        if args.select_gradle_version:
            # Interactive selection
            gradle_version = select_gradle_version_interactive()
        elif args.gradle_version:
            # Explicitly specified
            if args.gradle_version.lower() == 'latest':
                print_info("Fetching latest Gradle version...")
                gradle_version = get_latest_gradle_version()
                if not gradle_version:
                    print_warning("Could not fetch latest version")
                    gradle_version = get_config_default(config, 'gradle_version', DEFAULT_GRADLE_VERSION)
                print_success(f"Latest Gradle version: {gradle_version}")
            else:
                gradle_version = args.gradle_version
        else:
            # Use config default or hardcoded default
            gradle_version = get_config_default(config, 'gradle_version', DEFAULT_GRADLE_VERSION)

        # Never proceed with an empty Gradle version. Older or hand-edited config
        # files may carry a blank gradle_version, which get_config_default returns
        # as-is; that would call `gradle wrapper --gradle-version ""` and fail.
        if not gradle_version:
            gradle_version = DEFAULT_GRADLE_VERSION

        # Override CLI args with selected version
        args.gradle_version = gradle_version
        print_info(f"Using Gradle version: {gradle_version}")
        print()

        # Build rendering context
        # Config already loaded earlier

        # Prepare CLI args dict and map project_version to version
        cli_args_dict = vars(args)

        # Map project_version to version, but ONLY if explicitly set
        if 'project_version' in cli_args_dict and cli_args_dict['project_version'] is not None:
            cli_args_dict['version'] = cli_args_dict['project_version']
        elif 'version' in cli_args_dict:
            # Remove version if it exists but project_version wasn't set
            # This allows config defaults to be used
            del cli_args_dict['version']

        context_builder = ContextBuilder(
            config=config,
            env_vars=dict(os.environ),
            cli_args=cli_args_dict,
            template_metadata=metadata
        )
        context = context_builder.build_context()

        # version_policy precedence: explicit --version_policy > --latest (@*) > default (@pin)
        _vp = resolve_version_policy(args)
        if _vp is None:
            print_error("Invalid --version_policy '{}'. Use @pin, @*, @^, @~ or a range like "
                        "@>=1.0.0 (also accepts: pin, latest, minor, patch).".format(
                            getattr(args, 'version_policy', '')))
            return 1
        context['version_policy'] = _vp

        # Ensure required version variables are never empty. Older config files may
        # predate these defaults (key missing) or carry a blank value, and templates
        # reference them as placeholders, so an empty value would render an invalid
        # version catalog (e.g. kotlin = "", jdk = "") that Gradle rejects.
        for _vkey in ('kotlin_version', 'jdk_version', 'gradle_version'):
            if not context.get(_vkey):
                context[_vkey] = get_config_default(
                    config, _vkey, DEFAULT_PROJECT_DEFAULTS[_vkey]) or DEFAULT_PROJECT_DEFAULTS[_vkey]

        # Show context summary
        print_info("Context values:")
        important_keys = ['project_name', 'group', 'version', 'kotlin_version', 'gradle_version']
        for key in important_keys:
            if key in context:
                print(f"  * {key}: {context[key]}")
        print()

        # Generate project
        target_path = Path.cwd() / args.project_name
        generator = ProjectGenerator(
            template_path=template_path,
            context=context,
            target_path=target_path,
            template_metadata=metadata  # Pass metadata for hint compilation
        )

        # Execute generation
        success = generator.generate()

        if success:
            print()
            print_success(f"Project created successfully: {target_path}")
            print()
            print_info("Next steps:")
            print(f"  cd {args.project_name}")
            print("  ./gradlew build")
            print()

            # GitHub push instructions
            print_header("Push to GitHub")
            print()
            print("Your project is ready to push to GitHub!")
            print()
            print("Option 1: Create new repository on GitHub")
            print("  1. Go to https://github.com/new")
            print(f"  2. Repository name: {args.project_name}")
            print("  3. DO NOT initialize with README, .gitignore, or license")
            print("  4. Click 'Create repository'")
            print("  5. Then run:")
            print()
            print(f"     cd {args.project_name}")
            print()
            print("     # Using HTTPS (easier, requires username/password or token)")
            print(f"     git remote add origin https://github.com/YOUR_USERNAME/{args.project_name}.git")
            print("     git branch -M main")
            print("     git push -u origin main")
            print()
            print("     # OR using SSH (recommended, requires SSH key setup)")
            print(f"     git remote add origin git@github.com:YOUR_USERNAME/{args.project_name}.git")
            print("     git branch -M main")
            print("     git push -u origin main")
            print()
            print("Option 2: Using GitHub CLI (recommended)")
            print(f"  cd {args.project_name}")
            print(f"  gh repo create {args.project_name} --public --source=. --push")
            print()
            print("Option 3: Push to existing repository")
            print(f"  cd {args.project_name}")
            print("  # HTTPS:")
            print("  git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPO.git")
            print("  # OR SSH:")
            print("  git remote add origin git@github.com:YOUR_USERNAME/YOUR_REPO.git")
            print("  git branch -M main")
            print("  git push -u origin main")
            print()
            print("[TIP] SSH Setup: https://docs.github.com/en/authentication/connecting-to-github-with-ssh")
            print()
            print("[INFO] Verify committed files:")
            print("  git status        # Should be clean")
            print("  git log --oneline # Should show initial commit")
            print("  git ls-files      # Show all tracked files")
            print()
            return 0
        else:
            return 1

    except jinja2.UndefinedError as e:
        print()
        print_error(f"Template variable error: {e}")
        print_info("Check your template configuration or provide missing values via --config")
        return 1

    except Exception as e:
        print()
        print_error(f"Failed to create project: {e}")
        import traceback
        traceback.print_exc()
        return 1


def handle_subproject_command(args: argparse.Namespace,
                               paths: GradleInitPaths,
                               repo_manager: TemplateRepositoryManager) -> int:
    """
    Handle subproject command - Add a subproject to existing multi-module project.

    Args:
        args: Parsed arguments
        paths: GradleInit paths
        repo_manager: Template repository manager

    Returns:
        Exit code (0 for success)
    """
    # Find Gradle root
    root_path = find_gradle_root()
    if not root_path:
        print_error("Not in a Gradle project (no settings.gradle.kts found)")
        print_info("Run this command from within an existing Gradle project")
        return 1

    print_info(f"Gradle project root: {root_path}")

    # Find template
    template_path = repo_manager.find_template(args.template)
    if not template_path:
        print_error(f"Template not found: {args.template}")
        print_info("Available templates:")
        for name, tmpl_path in repo_manager.list_templates():
            print(f"  - {name}")
        return 1

    # Load template metadata
    metadata = TemplateMetadata(template_path, paths.compiled_templates)

    # Show help if requested
    if getattr(args, 'help', False):
        print(f"\nTemplate: {args.template}")
        print(f"Description: {metadata.metadata.get('description', 'No description')}")
        print()
        print("Usage: gradleInit subproject <name> --template", args.template, "[options]")
        print()
        print("Options:")
        print("  --group, -g GROUP     Override group ID")
        print("  --version_policy POLICY  Catalog update policy for merged libs: @pin (default),")
        print("                           @*, @^, @~, or a range like @>=1.0.0")
        print("  --latest              Shortcut for --version_policy @* (track newest)")
        print("  --config KEY=VALUE    Set configuration value (can be used multiple times)")
        print("  --interactive, -i     Interactive mode")
        print()

        # Show template arguments
        arguments = metadata.get_arguments()
        if arguments:
            print("Template-specific configuration (use with --config):")
            for arg in arguments:
                default_str = f" (default: {arg.default})" if arg.default is not None else ""
                print(f"  {arg.context_key}: {arg.help}{default_str}")
            print()

        # Show template hints
        hints = metadata.get_template_hints()
        if hints:
            print("Template variables:")
            for hint in hints:
                default_str = f" (default: {hint.default_value})" if hint.default_value else ""
                print(f"  {hint.name}: {hint.help_text or 'No description'}{default_str}")

        return 0

    # Check if template supports subproject mode
    subproject_config = metadata.metadata.get('subproject_mode')
    if not subproject_config:
        print_error(f"Template '{args.template}' does not support subproject mode")
        print_info("Only templates with 'subproject_mode' in TEMPLATE.md can be used")
        return 1

    # Load config
    config = load_config(paths.config_file)

    # Build context
    context = {}

    # Add defaults from config
    if 'defaults' in config:
        context.update(config['defaults'])
    if 'custom' in config:
        context.update(config['custom'])

    # Group: CLI > group of the root project (buildSrc conventions) > config
    # defaults > template default. Without this, a subproject in a root created
    # with --group com.company would get the template default com.example as
    # its Java package.
    if args.group:
        context['group'] = args.group
    else:
        root_group = detect_root_group(root_path)
        if root_group:
            context['group'] = root_group
            print_info(f"Group from root project: {root_group}")

    # Process --config arguments
    if args.config:
        for config_item in args.config:
            if '=' in config_item:
                key, value = config_item.split('=', 1)
                # Convert string booleans
                if value.lower() == 'true':
                    value = True
                elif value.lower() == 'false':
                    value = False
                context[key] = value
            else:
                print_error(f"Invalid config format: {config_item} (expected KEY=VALUE)")
                return 1

    # Set project_name to subproject name
    context['project_name'] = args.name

    # Get template hints and set defaults for all variables
    hints = metadata.get_template_hints()
    for hint in hints:
        if hint.name not in context and hint.default_value is not None:
            context[hint.name] = hint.default_value

    # Get template arguments and set defaults (including boolean defaults like enable_clikt)
    arguments = metadata.get_arguments()
    # Server templates (ktor, springboot) declare server_port: in a multiproject
    # the new module takes the next free port after the existing services
    # unless --config server_port=... says otherwise.
    if any(arg.context_key == 'server_port' for arg in arguments) and 'server_port' not in context:
        context['server_port'] = str(next_free_server_port(root_path))
        print_info(f"Server port: {context['server_port']}")
    for arg in arguments:
        if arg.context_key and arg.context_key not in context:
            if arg.default is not None:
                context[arg.context_key] = arg.default

    # Interactive prompts for template variables
    if args.interactive:
        for hint in hints:
            if hint.name in ['project_name']:
                continue
            current_value = context.get(hint.name, hint.default_value)
            prompted = prompt_with_validation(
                hint.help_text or hint.name,
                current_value,
                hint,
                allow_empty=True
            )
            if prompted:
                context[hint.name] = prompted

    # version_policy precedence: explicit --version_policy > --latest (@*) > default (@pin)
    _vp = resolve_version_policy(args)
    if _vp is None:
        print_error("Invalid --version_policy '{}'. Use @pin, @*, @^, @~ or a range like "
                    "@>=1.0.0 (also accepts: pin, latest, minor, patch).".format(
                        getattr(args, 'version_policy', '')))
        return 1
    context['version_policy'] = _vp

    # Ensure required version variables are never empty (older config files may
    # lack the defaults or carry blank values).
    for _vkey in ('kotlin_version', 'jdk_version', 'gradle_version'):
        if not context.get(_vkey):
            context[_vkey] = get_config_default(
                config, _vkey, DEFAULT_PROJECT_DEFAULTS[_vkey]) or DEFAULT_PROJECT_DEFAULTS[_vkey]

    # Print summary
    print()
    print("=" * 70)
    print(f"  Adding Subproject: {args.name}")
    print("=" * 70)
    apply_package_context(context, args.name)
    print_info(f"Template: {args.template}")
    print_info(f"Root project: {root_path}")
    print_info(f"Target directory: {root_path / args.name}")
    print_info(f"Package: {context['package']}")
    print()

    # Create subproject
    generator = SubprojectGenerator(
        template_path=template_path,
        template_metadata=metadata,
        context=context,
        root_path=root_path,
        subproject_name=args.name
    )

    if generator.generate():
        return 0
    return 1


GRADLE_POLICY_RE = re.compile(r'^\s*#\s*gradle\s+@(.+?)\s*$', re.MULTILINE)
GRADLE_DIST_RE = re.compile(r'(gradle-)(\d+(?:\.\d+){0,2}(?:-[\w.]+)?)(-(?:bin|all)\.zip)')
GRADLE_FINAL_VERSION_RE = re.compile(r'^\d+\.\d+(?:\.\d+)?$')


def _parse_gradle_policy(toml_text: str) -> Optional[str]:
    """Return the Gradle version policy from a '# gradle = @<policy>' comment.

    Returns the constraint without the leading '@' (e.g. 'pin', '*', '<10.0.0'),
    or None if no such comment exists.
    """
    match = GRADLE_POLICY_RE.search(toml_text)
    if not match:
        return None
    return match.group(1).strip()


def _extract_gradle_version(props_text: str) -> Optional[str]:
    """Return the Gradle version from a gradle-wrapper.properties distributionUrl."""
    match = GRADLE_DIST_RE.search(props_text)
    return match.group(2) if match else None


def _rewrite_distribution_url(props_text: str, new_version: str) -> str:
    """Rewrite only the version inside the distributionUrl, leaving the rest intact."""
    return GRADLE_DIST_RE.sub(lambda m: f"{m.group(1)}{new_version}{m.group(3)}", props_text)


def _select_gradle_target(current: str, available: List[str], policy: str) -> Optional[str]:
    """Pick the highest available version that satisfies the policy and beats current.

    Returns None for the 'pin' policy or when no newer satisfying version exists.
    """
    if policy in ('pin', ''):
        return None
    # A bare caret/tilde (e.g. '@^') is relative to the current version.
    constraint = VersionConstraintChecker.anchor(policy, current)
    checker = VersionConstraintChecker
    best = None
    for version in available:
        # Defensive: only consider final releases (ignore rc/nightly/snapshot/
        # milestone forms that may slip through, e.g. 9.7.0-<timestamp>+0000)
        if not GRADLE_FINAL_VERSION_RE.match(version):
            continue
        if not checker.satisfies(version, constraint):
            continue
        if checker.compare_versions(version, current) <= 0:
            continue
        if best is None or checker.compare_versions(version, best) > 0:
            best = version
    return best


def audit_version_sources(manager: 'VersionManager', maven_central=None,
                          plugin_portal=None) -> List[Dict[str, Any]]:
    """Cross-check every URL-backed catalog entry against BOTH registries
    (Maven Central and the Gradle Plugin Portal).

    This catches stale mirrors even when the local version is itself outdated:
    the configured source is compared with the other registry, not only with
    the local version. Verdicts:
        OK      configured source is authoritative (>= other registry)
        SWITCH  the other registry is newer or the configured one lacks the
                artifact entirely -> the URL points at the wrong registry
        STALE   the configured source's newest is older than our current
                version (impossible for a maintained registry)
        UNKNOWN artifact found on neither reachable registry
    """
    results: List[Dict[str, Any]] = []
    cmp = VersionConstraintChecker.compare_versions
    for entry in manager.entries:
        if not entry.url or '{{' in entry.current_version:
            continue
        group_id, artifact_id = manager.extract_artifact_coords(entry.url)
        if not group_id:
            continue
        is_portal = 'plugins.gradle.org' in entry.url
        primary = plugin_portal if is_portal else maven_central
        secondary = maven_central if is_portal else plugin_portal
        p_name = 'Gradle Plugin Portal' if is_portal else 'Maven Central'
        s_name = 'Maven Central' if is_portal else 'Gradle Plugin Portal'

        def _latest(client):
            if client is None:
                return None
            try:
                return client.get_latest_version(group_id, artifact_id)
            except Exception:
                return None

        p_latest = _latest(primary)
        s_latest = _latest(secondary)

        r: Dict[str, Any] = {
            'name': entry.name, 'current': entry.current_version,
            'source': p_name, 'source_latest': p_latest,
            'other': s_name, 'other_latest': s_latest,
            'suggested_url': None,
        }
        # A missing resolver must never masquerade as "not found": we can only
        # claim absence for registries we actually queried, and we must never
        # recommend switching to a registry when the configured one could not
        # be checked at all.
        _mods_hint = 'run: gradleInit modules --update'
        if p_latest is None and s_latest is None:
            r['verdict'] = 'UNKNOWN'
            if primary is None and secondary is None:
                r['message'] = f'no resolver available - {_mods_hint}'
            elif secondary is None:
                r['message'] = (f'not on {p_name}; {s_name} resolver not installed - '
                                f'{_mods_hint}')
            elif primary is None:
                r['message'] = (f'{p_name} resolver not installed - {_mods_hint}; '
                                f'not on {s_name} either')
            else:
                r['message'] = f'not found on either registry ({p_name}, {s_name})'
        elif p_latest is None:
            if primary is None:
                # Configured source unchecked; the other registry may be a
                # stale mirror, so do not recommend a switch.
                r['verdict'] = 'UNKNOWN'
                r['message'] = (f'{p_name} resolver not installed - {_mods_hint} '
                                f'({s_name} shows {s_latest}, authority unverified)')
            else:
                r['verdict'] = 'SWITCH'
                r['suggested_url'] = (f'https://plugins.gradle.org/plugin/{group_id}'
                                      if secondary is plugin_portal else
                                      f'https://mvnrepository.com/artifact/{group_id}/{artifact_id}')
                r['message'] = f'not on configured {p_name}; {s_name} has {s_latest}'
        elif s_latest is not None and cmp(s_latest, p_latest) > 0:
            r['verdict'] = 'SWITCH'
            r['suggested_url'] = (f'https://plugins.gradle.org/plugin/{group_id}'
                                  if secondary is plugin_portal else
                                  f'https://mvnrepository.com/artifact/{group_id}/{artifact_id}')
            r['message'] = (f'configured {p_name} is behind: {p_latest} vs '
                            f'{s_name} {s_latest}')
        elif cmp(entry.current_version, p_latest) > 0:
            r['verdict'] = 'STALE'
            r['message'] = (f'current {entry.current_version} is newer than {p_name} '
                            f'latest {p_latest} - configured source is a stale mirror')
        else:
            r['verdict'] = 'OK'
            note = ''
            if s_latest is not None and cmp(p_latest, s_latest) > 0:
                note = f'; {s_name} mirror is behind ({s_latest}) - correctly ignored'
            r['message'] = f'{p_name} {p_latest}{note}'
        results.append(r)
    return results


def print_source_audit(results: List[Dict[str, Any]]) -> int:
    """Print an audit table; return the number of actionable findings."""
    if not results:
        print_warning('No URL-backed literal entries to audit')
        return 0
    width = max(len(r['name']) for r in results)
    counts = {'OK': 0, 'SWITCH': 0, 'STALE': 0, 'UNKNOWN': 0}
    for r in results:
        counts[r['verdict']] += 1
        tag = {'OK': '[OK]    ', 'SWITCH': '[SWITCH]',
               'STALE': '[STALE!]', 'UNKNOWN': '[??]    '}[r['verdict']]
        print(f"  {tag} {r['name']:<{width}} : {r['message']}")
        if r.get('suggested_url'):
            print(f"  {'':8} {'':{width}}   -> {r['suggested_url']}")
    print()
    print(f"{len(results)} audited: {counts['OK']} ok, {counts['SWITCH']} switch, "
          f"{counts['STALE']} stale, {counts['UNKNOWN']} unknown")
    findings = counts['SWITCH'] + counts['STALE']
    if findings:
        print_warning(f'{findings} source finding(s) need action')
    elif counts['UNKNOWN']:
        print_warning(f"{counts['UNKNOWN']} entr{'y' if counts['UNKNOWN']==1 else 'ies'} "
                      f"could not be verified (see above)")
    else:
        print_success('all configured sources are authoritative')
    return findings


def handle_versions_command(args: argparse.Namespace) -> int:
    """
    Handle versions command - Check and update dependency versions.

    Args:
        args: Parsed arguments

    Returns:
        Exit code (0 for success)
    """
    # Find Gradle root
    root_path = find_gradle_root()
    if not root_path:
        print_error("Not in a Gradle project (no settings.gradle.kts found)")
        return 1

    toml_path = root_path / 'gradle' / 'libs.versions.toml'
    if not toml_path.exists():
        print_error(f"Version catalog not found: {toml_path}")
        return 1

    print_info(f"Checking versions in {toml_path}")
    print()

    # Parse TOML
    manager = VersionManager(toml_path)

    if not manager.entries:
        print_warning("No version entries found in [versions] section")
        return 0

    # Try to load Maven Central module
    maven_central = None
    plugin_portal = None
    try:
        # Try to import the module
        paths = GradleInitPaths()
        if paths.modules_dir.exists():
            sys.path.insert(0, str(paths.modules_dir))
            try:
                from resolvers.maven_central import MavenCentral
                maven_central = MavenCentral()
            except ImportError:
                pass
            try:
                from resolvers.gradle_plugin_portal import GradlePluginPortal
                plugin_portal = GradlePluginPortal()
            except ImportError:
                pass
    except Exception:
        pass

    # Source audit mode: compare every entry against both registries and exit
    if getattr(args, 'audit_sources', False):
        if maven_central is None and plugin_portal is None:
            print_error('No resolvers available - run: gradleInit modules --update')
            return 1
        audit = audit_version_sources(manager, maven_central, plugin_portal)
        findings = print_source_audit(audit)
        fixable = [r for r in audit if r['verdict'] == 'SWITCH' and r.get('suggested_url')]
        if fixable and getattr(args, 'fix', False):
            print()
            failed = 0
            for r in fixable:
                if manager.update_source_url(r['name'], r['suggested_url']):
                    print_success(f"Source URL updated: {r['name']} -> {r['suggested_url']}")
                else:
                    print_error(f"Could not update source URL for {r['name']}")
                    failed += 1
            print_info("Run 'gradleInit versions --update' to raise the version(s) "
                       "from the new source.")
            remaining = (findings - len(fixable)) + failed
            return 1 if remaining else 0
        if fixable:
            print_info("Run with --fix to apply the suggested URL switch(es).")
        return 1 if findings else 0

    # Get recent_hours from config (default 48)
    config = load_config(paths.config_file)
    recent_hours = config.get('versions', {}).get('maven_recent_hours', 48)
    include_recent = getattr(args, 'include_recent', False)
    force_latest = getattr(args, 'latest', False)
    results = manager.check_updates(maven_central, include_recent=include_recent, recent_hours=recent_hours, force_latest=force_latest, plugin_portal=plugin_portal)

    # Categorize results
    updates = []
    pinned = []
    skipped = []
    templated = []
    stale = []
    current = []
    violations = []
    too_recent = []
    unknown = []
    errors = []

    for r in results:
        if r['status'] == 'UPDATE':
            updates.append(r)
        elif r['status'] == 'PINNED':
            pinned.append(r)
        elif r['status'] == 'SKIP':
            skipped.append(r)
        elif r['status'] == 'TEMPLATED':
            templated.append(r)
        elif r['status'] == 'STALE_SOURCE':
            stale.append(r)
        elif r['status'] == 'CURRENT':
            current.append(r)
        elif r['status'] == 'VIOLATE':
            violations.append(r)
        elif r['status'] == 'NOT_FOUND':
            skipped.append(r)  # Count as skipped
        elif r['status'] == 'TOO_RECENT':
            too_recent.append(r)
        elif r['status'] == 'UNKNOWN':
            unknown.append(r)
        else:
            errors.append(r)

    # Gradle wrapper version (separate from the TOML; policy from a '# gradle = @...'
    # comment, value lives in gradle/wrapper/gradle-wrapper.properties)
    gradle_result = None
    gradle_props = root_path / 'gradle' / 'wrapper' / 'gradle-wrapper.properties'
    gradle_policy = _parse_gradle_policy(toml_path.read_text(encoding='utf-8'))
    if gradle_policy is not None and gradle_props.exists():
        gradle_current = _extract_gradle_version(gradle_props.read_text(encoding='utf-8'))
        if gradle_current:
            if gradle_policy in ('pin', ''):
                gradle_result = {'name': 'gradle', 'current': gradle_current,
                                 'status': 'PINNED', 'message': '@pin'}
            else:
                try:
                    available = fetch_gradle_versions()
                except Exception:
                    available = []
                target = _select_gradle_target(gradle_current, available, gradle_policy) if available else None
                if target:
                    gradle_result = {'name': 'gradle', 'current': gradle_current,
                                     'latest': target, 'status': 'UPDATE', 'message': '@' + gradle_policy}
                else:
                    gradle_result = {'name': 'gradle', 'current': gradle_current,
                                     'status': 'CURRENT', 'message': 'up to date'}
    gradle_update = None
    if gradle_result and gradle_result['status'] == 'UPDATE':
        if not args.dependency or args.dependency == 'gradle':
            gradle_update = gradle_result

    # Display results
    max_name_len = max(len(r['name']) for r in results) if results else 10

    for r in results:
        name = r['name'].ljust(max_name_len)
        curr = r['current']

        if r['status'] == 'UPDATE':
            latest = r['latest']
            print(f"  [UPDATE]  {name}: {curr} -> {latest} ({r['message']})")
        elif r['status'] == 'CURRENT':
            print(f"  [CURRENT] {name}: {curr} (up to date)")
        elif r['status'] == 'PINNED':
            print(f"  [PINNED]  {name}: {curr} ({r['message']})")
        elif r['status'] == 'SKIP':
            print(f"  [SKIP]    {name}: {curr} ({r['message']})")
        elif r['status'] == 'TEMPLATED':
            print(f"  [TEMPL]   {name}: {curr} ({r['message']})")
        elif r['status'] == 'STALE_SOURCE':
            print(f"  [STALE!]  {name}: {curr} ({r['message']})")
        elif r['status'] == 'NOT_FOUND':
            print(f"  [SKIP]    {name}: {curr} ({r['message']})")
        elif r['status'] == 'TOO_RECENT':
            latest = r['latest']
            print(f"  [RECENT]  {name}: {curr} -> {latest} ({r['message']})")
        elif r['status'] == 'VIOLATE':
            print(f"  [VIOLATE] {name}: {r['message']}")
        elif r['status'] == 'UNKNOWN':
            print(f"  [UNKNOWN] {name}: {curr} ({r['message']})")
        elif r['status'] == 'NO_API':
            print(f"  [NO_API]  {name}: {curr} (Maven Central API not available)")
        else:
            print(f"  [ERROR]   {name}: {r['message']}")

    if gradle_result:
        gname = gradle_result['name'].ljust(max(max_name_len, len('gradle')))
        gcur = gradle_result['current']
        if gradle_result['status'] == 'UPDATE':
            print(f"  [UPDATE]  {gname}: {gcur} -> {gradle_result['latest']} ({gradle_result['message']})")
        elif gradle_result['status'] == 'PINNED':
            print(f"  [PINNED]  {gname}: {gcur} ({gradle_result['message']})")
        else:
            print(f"  [CURRENT] {gname}: {gcur} (up to date)")

    print()

    # Summary
    summary_parts = []
    if updates:
        summary_parts.append(f"{len(updates)} updates available")
    if too_recent:
        summary_parts.append(f"{len(too_recent)} too recent")
    if pinned:
        summary_parts.append(f"{len(pinned)} pinned")
    if skipped:
        summary_parts.append(f"{len(skipped)} skipped")
    if templated:
        summary_parts.append(f"{len(templated)} templated")
    if stale:
        summary_parts.append(f"{len(stale)} STALE SOURCE(S) - action needed")
    if current:
        summary_parts.append(f"{len(current)} current")
    if violations:
        summary_parts.append(f"{len(violations)} constraint violations")
    if unknown:
        summary_parts.append(f"{len(unknown)} unknown constraints")

    if gradle_update:
        summary_parts.append("1 gradle update")

    print(', '.join(summary_parts))

    # Apply updates if requested
    if args.update and (updates or gradle_update):
        print()

        if not args.yes:
            response = input("Apply updates? [y/N] ").strip().lower()
            if response != 'y':
                print("Aborted.")
                return 0

        for r in updates:
            if args.dependency and r['name'] != args.dependency:
                continue

            old_version = r['current']
            new_version = r['latest']

            if manager.update_version(r['name'], new_version):
                print_success(f"Updated {r['name']}: {old_version} -> {new_version}")
            else:
                print_error(f"Failed to update {r['name']}")

        if gradle_update:
            new_version = gradle_update['latest']
            try:
                props_text = gradle_props.read_text(encoding='utf-8')
                write_text_lf(gradle_props,
                              _rewrite_distribution_url(props_text, new_version))
                print_success(f"Updated gradle: {gradle_update['current']} -> {new_version}")
            except Exception as e:
                print_error(f"Failed to update gradle: {e}")

        # README badges follow the catalog (Kotlin, JDK, Gradle, Ktor, ...)
        for change in sync_readme_badges(root_path):
            print_success(f"README {change}")

    elif args.update and not (updates or gradle_update):
        print("No updates available.")

    elif not args.check and not args.update:
        # Default: just show status (already done above)
        if updates:
            print()
            print("Run 'gradleInit versions --update' to apply updates.")

    return 0


def handle_keys_command(args: argparse.Namespace) -> int:
    """Handle keys command - Manage signing keys."""
    security = RepositorySecurity()

    if args.generate:
        if not ensure_cryptography():
            print_error("Security features require 'cryptography' package")
            return 1

        try:
            private_path, public_path = security.generate_keypair(args.generate)
            print_success(f"Generated keypair '{args.generate}'")
            print_info(f"Private key: {private_path}")
            print_info(f"Public key:  {public_path}")
            print()
            print_warning("Keep your private key secure!")
            print_info("Share the public key with users who need to verify your signatures.")
        except FileExistsError as e:
            print_error(str(e))
            return 1
        except Exception as e:
            print_error(f"Failed to generate keypair: {e}")
            return 1
        return 0

    if args.import_key:
        if not ensure_cryptography():
            print_error("Security features require 'cryptography' package")
            return 1

        name, source = args.import_key
        try:
            key_path = security.import_public_key(name, source)
            print_success(f"Imported public key '{name}'")
            print_info(f"Saved to: {key_path}")
        except FileExistsError as e:
            print_error(str(e))
            return 1
        except Exception as e:
            print_error(f"Failed to import key: {e}")
            return 1
        return 0

    if args.export:
        key_pem = security.get_public_key(args.export)
        if key_pem is None:
            print_error(f"Key '{args.export}' not found")
            return 1

        print(key_pem.decode('utf-8'))
        return 0

    if args.delete:
        if args.delete == 'official':
            print_error("Cannot delete embedded official key")
            return 1

        deleted = False
        for suffix in ['.private.pem', '.public.pem']:
            key_path = security.keys_dir / f"{args.delete}{suffix}"
            if key_path.exists():
                key_path.unlink()
                deleted = True

        if deleted:
            print_success(f"Deleted key '{args.delete}'")
        else:
            print_error(f"Key '{args.delete}' not found")
            return 1
        return 0

    # Default: list keys
    keys = security.list_keys()

    print("Available keys:")
    print()
    for key in keys:
        key_type = key['type']
        has_private = " (can sign)" if key['has_private'] else ""
        if key['name'] == 'official':
            print(f"  official  [embedded] - Official gradleInit key")
        else:
            print(f"  {key['name']}  [{key_type}]{has_private}")

    return 0


def handle_sign_command(args: argparse.Namespace) -> int:
    """Handle sign command - Sign a repository."""
    if not ensure_cryptography():
        print_error("Security features require 'cryptography' package")
        return 1

    security = RepositorySecurity()
    repo_path = Path(args.repo).resolve()

    if not repo_path.exists():
        print_error(f"Repository not found: {repo_path}")
        return 1

    try:
        checksums_path, sig_path = security.sign_repository(repo_path, args.key)
        print_success(f"Repository signed with key '{args.key}'")
        print_info(f"Checksums: {checksums_path}")
        print_info(f"Signature: {sig_path}")
        print()
        print_info("Commit these files to your repository:")
        print(f"  git add {RepositorySecurity.CHECKSUMS_FILE} {RepositorySecurity.SIGNATURE_FILE}")
        print("  git commit -m 'Signed release'")
    except FileNotFoundError as e:
        print_error(str(e))
        return 1
    except Exception as e:
        print_error(f"Failed to sign repository: {e}")
        return 1

    return 0


def handle_verify_command(args: argparse.Namespace) -> int:
    """Handle verify command - Verify repository signature."""
    if not ensure_cryptography():
        print_error("Security features require 'cryptography' package")
        return 1

    security = RepositorySecurity()
    repo_path = Path(args.repo).resolve()
    key_name = args.key or 'official'

    if not repo_path.exists():
        print_error(f"Repository not found: {repo_path}")
        return 1

    success, message = security.verify_repository(repo_path, key_name)

    if success:
        print_success(f"Verification PASSED: {message}")
        return 0
    else:
        print_error(f"Verification FAILED: {message}")
        return 1


def handle_modules_command(args: argparse.Namespace, paths: 'GradleInitPaths') -> int:
    """Handle modules command - Manage modules."""

    module_loader = ModuleLoader(paths)

    # Handle --download
    if hasattr(args, 'download') and args.download:
        success = module_loader.force_download_modules()
        return 0 if success else 1

    # Handle --update
    if hasattr(args, 'update') and args.update:
        success = module_loader.update_modules()
        return 0 if success else 1

    # Handle --info
    if hasattr(args, 'info') and args.info:
        info = module_loader.get_modules_info()

        print_header("Modules Information")
        print(f"Installed: {info.get('installed', False)}")

        if info.get('installed'):
            print(f"Path: {info.get('path')}")
            print(f"Version: {info.get('version', 'unknown')}")
            print(f"Commit: {info.get('commit', 'unknown')}")
            print()
            print("Available features:")
            print(f"  Maven Central: {info.get('maven_central', False)}")
            print(f"  Spring Boot BOM: {info.get('spring_boot', False)}")
            print(f"  Update Manager: {info.get('updater', False)}")
        else:
            print()
            print("Modules not installed")
            print("Run: gradleInit modules --download")

        return 0

    # Load config for repository management
    config = load_config(paths.config_file)

    if 'module_repositories' not in config:
        config['module_repositories'] = {
            'official': {
                'url': MODULES_REPO,
                'key': 'official'
            }
        }

    if hasattr(args, 'list') and args.list:
        print("Module repositories:")
        print()
        for name, repo_info in config.get('module_repositories', {}).items():
            url = repo_info.get('url', 'N/A')
            key = repo_info.get('key', 'unverified')
            trust = repo_info.get('trust', 'verified' if key else 'unverified')
            print(f"  {name}")
            print(f"    URL: {url}")
            print(f"    Trust: {trust} (key: {key})")
            print()
        return 0

    if hasattr(args, 'add_repo') and args.add_repo:
        name, url = args.add_repo

        if name in config.get('module_repositories', {}):
            print_error(f"Repository '{name}' already exists")
            return 1

        repo_config = {'url': url}

        if args.key:
            repo_config['key'] = args.key
            repo_config['trust'] = TRUST_VERIFIED
        elif args.unverified:
            repo_config['trust'] = TRUST_UNVERIFIED
            print()
            print_warning("WARNING: Adding UNVERIFIED repository")
            print_warning("Code from this repository will be executed.")
            print_warning("Only add repositories you trust completely.")
            print()
            response = input("Type 'yes' to continue: ").strip()
            if response != 'yes':
                print("Aborted.")
                return 1
        else:
            print_error("Must specify --key KEYNAME or --unverified")
            return 1

        config['module_repositories'][name] = repo_config

        # Save config
        save_config(paths.config_file, config)
        print_success(f"Added repository '{name}'")
        return 0

    if hasattr(args, 'remove_repo') and args.remove_repo:
        name = args.remove_repo

        if name == 'official':
            print_error("Cannot remove official repository")
            return 1

        if name not in config.get('module_repositories', {}):
            print_error(f"Repository '{name}' not found")
            return 1

        del config['module_repositories'][name]
        save_config(paths.config_file, config)
        print_success(f"Removed repository '{name}'")
        return 0

    # Default: show info
    return handle_modules_command(
        argparse.Namespace(info=True, download=False, update=False, list=False, add_repo=None, remove_repo=None, key=None, unverified=False),
        paths
    )


def save_config(config_file: Path, config: Dict[str, Any]):
    """Save configuration to TOML file."""
    config_file.parent.mkdir(parents=True, exist_ok=True)

    lines = []

    for section, values in config.items():
        lines.append(f"[{section}]")
        if isinstance(values, dict):
            for key, value in values.items():
                if isinstance(value, dict):
                    # Inline table for nested dicts
                    inner = ', '.join(f'{k} = "{v}"' if isinstance(v, str) else f'{k} = {v}'
                                     for k, v in value.items())
                    lines.append(f'{key} = {{ {inner} }}')
                elif isinstance(value, str):
                    lines.append(f'{key} = "{value}"')
                elif isinstance(value, bool):
                    lines.append(f'{key} = {str(value).lower()}')
                else:
                    lines.append(f'{key} = {value}')
        lines.append('')

    write_text_lf(config_file, '\n'.join(lines))


# ============================================================================
# CLI Entry Point
# ============================================================================

# ============================================================================
# Self-update (gradleInit --update)
# ============================================================================

SEMVER_TAG_RE = re.compile(r'^v(\d+)\.(\d+)\.(\d+)$')


def detect_install_type(script_path: Path) -> str:
    """Return 'git' if the script lives in a git working tree, else 'single-file'."""
    script_dir = script_path.resolve().parent
    try:
        result = subprocess.run(
            ['git', '-C', str(script_dir), 'rev-parse', '--is-inside-work-tree'],
            capture_output=True, text=True
        )
        if result.returncode == 0 and result.stdout.strip() == 'true':
            return 'git'
    except (OSError, subprocess.SubprocessError):
        pass
    return 'single-file'


def _select_latest_tag(tag_names: List[str]) -> Optional[str]:
    """Return the highest semantic-version tag (vX.Y.Z) from the list."""
    best = None
    best_key = None
    for name in tag_names:
        match = SEMVER_TAG_RE.match(name.strip())
        if not match:
            continue
        key = tuple(int(group) for group in match.groups())
        if best_key is None or key > best_key:
            best_key, best = key, name.strip()
    return best


def _verify_single_file(script_bytes: bytes, checksums_bytes: bytes,
                        signature: bytes, public_key_pem: bytes,
                        script_name: str = "gradleInit.py") -> Tuple[bool, str]:
    """Verify a downloaded gradleInit.py against signed CHECKSUMS.

    The signature must validate over the raw CHECKSUMS bytes, and the script's
    SHA-256 must match its entry in CHECKSUMS. The signature is checked over the
    exact downloaded bytes (no re-encoding, to keep line endings intact).
    """
    try:
        public_key = serialization.load_pem_public_key(public_key_pem)
    except Exception as exc:
        return False, f"Invalid public key: {exc}"

    # Normalize line endings so a CRLF download (proxy/transport) still matches the
    # LF-signed content; mirrors RepositorySecurity._get_file_hash exactly.
    checksums_bytes = _normalize_text_bytes(checksums_bytes)
    script_bytes = _normalize_text_bytes(script_bytes)

    try:
        public_key.verify(
            signature,
            checksums_bytes,
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except Exception:
        return False, "Signature verification FAILED - aborting self-update"

    expected = None
    for line in checksums_bytes.decode('utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and Path(parts[1].strip()).as_posix().endswith(script_name):
            expected = parts[0].strip()
            break
    if expected is None:
        return False, f"No checksum entry for {script_name}"

    actual = hashlib.sha256(script_bytes).hexdigest()
    if actual != expected:
        return False, "Downloaded gradleInit.py does not match the signed checksum"

    return True, "Signature and checksum verified"


def _http_get(url: str, timeout: int = 30) -> bytes:
    """Fetch raw bytes from a URL."""
    import urllib.request
    request = urllib.request.Request(url, headers={'User-Agent': 'gradleInit'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _fetch_tags(slug: str) -> List[str]:
    """Fetch tag names for a repository via the GitHub API."""
    data = json.loads(_http_get(f"https://api.github.com/repos/{slug}/tags?per_page=100").decode('utf-8'))
    return [item.get('name', '') for item in data]


def self_update_git(script_path: Path) -> int:
    """Update a git-based install via fast-forward pull."""
    repo_dir = script_path.resolve().parent
    try:
        top = subprocess.run(
            ['git', '-C', str(repo_dir), 'rev-parse', '--show-toplevel'],
            capture_output=True, text=True
        )
        repo_root = Path(top.stdout.strip()) if top.returncode == 0 else repo_dir
    except (OSError, subprocess.SubprocessError):
        repo_root = repo_dir

    print(f"-> Git install detected; pulling latest in {repo_root}")
    # Run git with inherited stdio: ssh key-passphrase and credential prompts
    # need the terminal. capture_output would suppress the prompt and turn a
    # passphrase-protected key into "Permission denied (publickey)".
    result = subprocess.run(['git', '-C', str(repo_root), 'pull', '--ff-only'])
    if result.returncode != 0:
        print("[ERROR] 'git pull --ff-only' failed (see git output above).")
        print("-> Common causes:")
        print("   - Local changes or divergence: resolve manually, then retry.")
        print("   - SSH auth ('Permission denied (publickey)'): load your key first:")
        print("       eval $(ssh-agent) && ssh-add ~/.ssh/<your-key>")
        print("     or switch the remote to HTTPS for anonymous pulls:")
        print(f"       git -C {repo_root} remote set-url origin https://github.com/{SELF_REPO_SLUG}.git")
        return 1
    print("[OK] Repository updated.")
    return 0


def self_update_single_file(script_path: Path) -> int:
    """Update a single-file install by downloading the latest signed release tag."""
    print("-> Single-file install detected; updating from the latest release tag")
    try:
        tags = _fetch_tags(SELF_REPO_SLUG)
    except Exception as exc:
        print(f"[ERROR] Could not fetch tags from GitHub: {exc}")
        return 1

    tag = _select_latest_tag(tags)
    if not tag:
        print("[ERROR] No release tag (vX.Y.Z) found")
        return 1
    print(f"-> Latest release tag: {tag}")

    raw = f"https://raw.githubusercontent.com/{SELF_REPO_SLUG}/{tag}"
    try:
        script_bytes = _http_get(f"{raw}/gradleInit.py")
        checksums_bytes = _http_get(f"{raw}/CHECKSUMS.sha256")
        signature = _http_get(f"{raw}/CHECKSUMS.sig")
    except Exception as exc:
        print(f"[ERROR] Download failed: {exc}")
        return 1

    public_key_pem = OFFICIAL_PUBLIC_KEY.encode('utf-8')
    ok, message = _verify_single_file(script_bytes, checksums_bytes, signature, public_key_pem)
    if not ok:
        print(f"[ERROR] {message}")
        return 1
    print(f"-> {message}")

    target = script_path.resolve()
    backup = target.with_name(target.name + '.bak')
    tmp = target.with_name(target.name + '.new')
    try:
        tmp.write_bytes(script_bytes)
        shutil.copymode(target, tmp)
        shutil.copy2(target, backup)
        os.replace(tmp, target)
    except Exception as exc:
        print(f"[ERROR] Could not replace {target}: {exc}")
        return 1
    print(f"[OK] Updated to {tag}. Previous version backed up as {backup.name}")
    return 0


def handle_self_update(script_path: Optional[Path] = None) -> int:
    """Dispatch self-update based on the detected installation type."""
    if script_path is None:
        script_path = Path(__file__)
    if detect_install_type(script_path) == 'git':
        return self_update_git(script_path)
    return self_update_single_file(script_path)


def _self_update_target(update_flag: bool, command: Optional[str]) -> Optional[str]:
    """Resolve what the global --update flag should do.

    - no subcommand        -> 'self' (update the tool only)
    - subcommand 'all'     -> 'all'  (tool + templates + modules)
    - any other subcommand -> None   (templates/modules/versions own their --update)
    """
    if not update_flag:
        return None
    if command is None:
        return 'self'
    if command.lower() == 'all':
        return 'all'
    return None


def handle_update_all(repo_manager: 'TemplateRepositoryManager',
                      module_loader: 'ModuleLoader') -> int:
    """Update gradleInit itself, the template repositories and the modules."""
    overall = 0

    print_header("Updating gradleInit")
    if handle_self_update() != 0:
        overall = 1

    print()
    print_header("Updating Template Repositories")
    if repo_manager.ensure_official_templates():
        results = repo_manager.update_all()
        for repo_name, success in results.items():
            if success:
                print_success(f"{repo_name} updated")
            else:
                print_error(f"{repo_name} update failed")
                overall = 1
    else:
        print_error("Failed to clone or locate official templates")
        overall = 1

    print()
    print_header("Updating Modules")
    if not module_loader.update_modules():
        overall = 1

    print()
    if overall == 0:
        print_success("All components updated (gradleInit, templates, modules)")
    else:
        print_warning("Some updates failed; see the messages above")
    return overall


def print_environment_diagnostics(paths: 'GradleInitPaths') -> None:
    """Print environment and cache diagnostics. Shown by --version so issues
    like a missing YAML parser or a stale cache are visible at a glance."""
    import platform
    print(f"Python:        {platform.python_version()}")
    print(f"YAML parser:   {'PyYAML' if HAS_YAML else 'MISSING (run gradleInit to install pyyaml)'}")
    print(f"Config:        {paths.config_file}")
    print(f"Templates:     {paths.official_templates}")
    compiled = paths.compiled_templates
    files = sum(1 for p in compiled.rglob('*') if p.is_file()) if compiled.exists() else 0
    marker = paths.cache_dir / '.tool_version'
    try:
        stamp = marker.read_text(encoding='utf-8').strip() if marker.exists() else 'none'
    except OSError:
        stamp = 'unknown'
    status = 'rebuilt after version change' if getattr(paths, 'cache_rebuilt', False) else 'up to date'
    print(f"Cache:         {files} compiled file(s), stamp {stamp} ({status})")


def main():
    """Main entry point"""

    # If --version is requested, show the version plus environment/cache
    # diagnostics (and run the cache check), then exit.
    if '--version' in sys.argv or '-v' in sys.argv:
        print(f"gradleInit v{SCRIPT_VERSION}")
        try:
            diag_paths = GradleInitPaths()
            diag_paths.ensure_structure()
            print_environment_diagnostics(diag_paths)
        except Exception as exc:
            print_warning(f"diagnostics unavailable: {exc}")
        return 0
    else:
        print(f"gradleInit v{SCRIPT_VERSION}")
        print()

    # Check git availability
    if not GIT_AVAILABLE:
        print_warning("Git not found!")
        print()
        print("gradleInit requires git for:")
        print("  * Template repository management")
        print("  * Template updates")
        print("  * Custom template repositories")
        print()
        print("Please install git:")
        print()
        print("  macOS:    brew install git")
        print("  Ubuntu:   sudo apt-get install git")
        print("  Windows:  https://git-scm.com/download/win")
        print()
        return 1

    # Initialize paths
    paths = GradleInitPaths()
    paths.ensure_structure()

    # Load config and ensure maven.recent_hours exists
    config = load_config(paths.config_file)
    if 'maven' not in config:
        config['maven'] = {}
    if 'recent_hours' not in config.get('maven', {}):
        config['maven']['recent_hours'] = 48
        save_config(paths.config_file, config)
    recent_hours = config.get('maven', {}).get('recent_hours', 48)

    # Initialize module loader
    module_loader = ModuleLoader(paths)

    # Initialize repository manager
    repo_manager = TemplateRepositoryManager(paths)

    # Phase 1: Parse to get basic args and check for special commands
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument('--scoop-shims-install', action='store_true')
    parser.add_argument('--scoop-shims-uninstall', action='store_true')
    parser.add_argument('--update', action='store_true')
    parser.add_argument('--no-interactive', action='store_true')
    parser.add_argument('command', nargs='?')
    parser.add_argument('--template')

    phase1_args, remaining = parser.parse_known_args()

    # Handle self-update first (no subcommand -> update the tool; 'all' -> update
    # tool + templates + modules; templates/modules/versions own their own --update)
    update_target = _self_update_target(phase1_args.update, phase1_args.command)
    if update_target == 'self':
        return handle_self_update()
    if update_target == 'all':
        return handle_update_all(repo_manager, module_loader)

    # Handle Scoop shims commands first
    if phase1_args.scoop_shims_install:
        success = install_scoop_shims()
        return 0 if success else 1

    if phase1_args.scoop_shims_uninstall:
        success = uninstall_scoop_shims()
        return 0 if success else 1

    # Load modules (auto-download on demand for init command, but not in non-interactive mode)
    if phase1_args.command == 'init':
        auto_download = not phase1_args.no_interactive
        module_loader.ensure_modules(auto_download=auto_download)

    # Phase 2: Create full parser
    full_parser = DynamicCLIBuilder.create_base_parser()

    # If init command with template, add template-specific arguments
    if phase1_args.command == 'init' and phase1_args.template:
        template_path = repo_manager.find_template(phase1_args.template)
        if template_path:
            metadata = TemplateMetadata(template_path)
            full_parser = DynamicCLIBuilder.add_template_arguments(full_parser, metadata)

    # Parse all arguments
    args = full_parser.parse_args()

    # Route to command handlers
    if not args.command:
        full_parser.print_help()
        return 1

    if args.command == 'templates':
        return handle_templates_command(args, repo_manager)

    elif args.command == 'config':
        return handle_config_command(args, paths)

    elif args.command == 'init':
        return handle_init_command(args, paths, repo_manager)

    elif args.command == 'subproject':
        return handle_subproject_command(args, paths, repo_manager)

    elif args.command == 'versions':
        return handle_versions_command(args)

    elif args.command == 'keys':
        return handle_keys_command(args)

    elif args.command == 'sign':
        return handle_sign_command(args)

    elif args.command == 'verify':
        return handle_verify_command(args)

    elif args.command == 'modules':
        return handle_modules_command(args, paths)

    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[ERROR] Operation cancelled by user")
        sys.exit(130)
    except Exception as e:
        print(f"\n[ERROR] Unexpected error: {e}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        sys.exit(1)
