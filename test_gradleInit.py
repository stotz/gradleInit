#!/usr/bin/env python3
"""
Comprehensive Test Suite for gradleInit.py v1.3.0

Tests for:
- Template Engine (ContextBuilder, Jinja2, ProjectGenerator)
- All 4 Templates (kotlin-single, kotlin-multi, springboot, ktor)
- Gradle Build Integration (compiles and tests generated projects)
- Module System
- GitHub URL Parsing

Usage:
    python test_gradleInit_comprehensive.py
    python -m pytest test_gradleInit_comprehensive.py -v
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
import sys
import time

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

# Import gradleInit
try:
    import importlib.util

    current_dir = os.path.dirname(os.path.abspath(__file__))
    gradleinit_path = os.path.join(current_dir, 'gradleInit.py')

    if not os.path.exists(gradleinit_path):
        raise ImportError(f"gradleInit.py not found in {current_dir}")

    spec = importlib.util.spec_from_file_location("gradleInit", gradleinit_path)
    gradleInit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gradleInit)

    # Import everything we need
    GradleInitPaths = gradleInit.GradleInitPaths
    TemplateRepository = gradleInit.TemplateRepository
    TemplateRepositoryManager = gradleInit.TemplateRepositoryManager
    TemplateMetadata = gradleInit.TemplateMetadata
    ContextBuilder = gradleInit.ContextBuilder
    ProjectGenerator = gradleInit.ProjectGenerator
    parse_github_url = gradleInit.parse_github_url

except ImportError as e:
    print(f"Error importing gradleInit: {e}")
    sys.exit(1)


# ============================================================================
# Test GitHub URL Parsing
# ============================================================================

def installed_java_major():
    """Major version of the java on PATH (JAVA_HOME first), or None."""
    import re as _re
    candidates = []
    java_home = os.environ.get('JAVA_HOME')
    if java_home:
        candidates.append(os.path.join(java_home, 'bin', 'java'))
    candidates.append('java')
    for java in candidates:
        try:
            out = subprocess.run([java, '-version'], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        match = _re.search(r'version "(\d+)(?:\.(\d+))?', out.stderr + out.stdout)
        if match:
            major = int(match.group(1))
            return int(match.group(2)) if major == 1 and match.group(2) else major
    return None


class TestGitHubURLParsing(unittest.TestCase):
    """Test parse_github_url function"""

    def test_parse_simple_repo_url(self):
        """Test simple repository URL"""
        result = parse_github_url("https://github.com/stotz/gradleInit")
        self.assertIsNotNone(result)
        clone_url, subdir = result
        self.assertEqual(clone_url, "https://github.com/stotz/gradleInit.git")
        self.assertIsNone(subdir)

    def test_parse_tree_url_with_subdir(self):
        """Test tree URL with subdirectory"""
        result = parse_github_url("https://github.com/stotz/gradleInitTemplates/tree/main/kotlin-single")
        self.assertIsNotNone(result)
        clone_url, subdir = result
        self.assertEqual(clone_url, "https://github.com/stotz/gradleInitTemplates.git")
        self.assertEqual(subdir, "kotlin-single")

    def test_parse_url_without_protocol(self):
        """Test URL without https://"""
        result = parse_github_url("github.com/stotz/gradleInit")
        self.assertIsNotNone(result)
        clone_url, subdir = result
        self.assertEqual(clone_url, "https://github.com/stotz/gradleInit.git")

    def test_parse_tree_url_deep_path(self):
        """Test tree URL with deep path"""
        result = parse_github_url("https://github.com/user/repo/tree/branch/path/to/template")
        self.assertIsNotNone(result)
        clone_url, subdir = result
        self.assertEqual(clone_url, "https://github.com/user/repo.git")
        self.assertEqual(subdir, "path/to/template")

    def test_parse_non_github_url(self):
        """Test non-GitHub URL returns None"""
        result = parse_github_url("https://gitlab.com/user/repo")
        self.assertIsNone(result)


# ============================================================================
# Template Generation & Gradle Build Tests
# ============================================================================

class TestTemplateGeneration(unittest.TestCase):
    """Test template generation and Gradle builds"""

    @classmethod
    def setUpClass(cls):
        """Setup test environment once"""
        cls.test_root = Path(tempfile.mkdtemp(prefix="gradleInit_test_"))
        cls.templates_dir = cls.test_root / "templates"
        cls.projects_dir = cls.test_root / "projects"
        cls.projects_dir.mkdir()

        # The sibling checkout is the state under development; the GitHub clone
        # is the fallback (CI without a checkout). Testing GitHub while a local
        # checkout exists would test the last release instead of the working copy.
        sibling = Path(gradleinit_path).resolve().parent.parent / 'gradleInitTemplates'
        if (sibling / 'kotlin-single' / 'TEMPLATE.md').exists():
            print(f"\nUsing local templates checkout: {sibling}")
            shutil.copytree(sibling, cls.templates_dir, ignore=shutil.ignore_patterns('.git'))
        else:
            print("\nFetching templates from GitHub (no local checkout found)...")
            result = subprocess.run(
                ['git', 'clone', '--depth', '1',
                 'https://github.com/stotz/gradleInitTemplates.git',
                 str(cls.templates_dir)],
                capture_output=True,
                text=True
            )
            if result.returncode != 0:
                raise RuntimeError(f"Failed to clone templates: {result.stderr}")
            print(f"[OK] Templates cloned to {cls.templates_dir}")

    @classmethod
    def tearDownClass(cls):
        """Cleanup after all tests"""
        # Keep test files for debugging on failure
        print(f"\n-> Test files kept at: {cls.test_root}")
        print("  To cleanup manually: rm -rf /c/tmp/gradleInit_test_*")
        # if cls.test_root.exists():
        #     shutil.rmtree(cls.test_root, ignore_errors=True)

    def _generate_project(self, template_name: str, project_name: str, **kwargs) -> Path:
        """
        Generate a project from template.

        Args:
            template_name: Name of template (kotlin-single, kotlin-multi, etc.)
            project_name: Name for generated project
            **kwargs: Additional context variables

        Returns:
            Path to generated project
        """
        print(f"\n{'=' * 70}")
        print(f"  GENERATING: {template_name} -> {project_name}")
        print(f"{'=' * 70}")

        template_path = self.templates_dir / template_name
        self.assertTrue(template_path.exists(), f"Template not found: {template_name}")

        project_path = self.projects_dir / project_name
        print(f"-> Target: {project_path}")

        if project_path.exists():
            shutil.rmtree(project_path)

        # Build context. Versions come from the tool defaults (kept in sync with
        # the SSoT by version_sync) and the toolchain from the installed JDK:
        # a hard-coded JDK that is not installed fails every gradle build test.
        defaults = gradleInit.DEFAULT_PROJECT_DEFAULTS
        context = {
            'project_name': project_name,
            'group': 'com.test',
            'version': '1.0.0',
            'kotlin_version': defaults['kotlin_version'],
            'gradle_version': defaults['gradle_version'],
            'jdk_version': installed_java_major() or int(defaults['jdk_version']),
            'vendor': 'Test Vendor',
            'date': '2025-11-15',
            # Feature flags. Kover and SBOM are deliberately NOT switched off:
            # the generators apply the TEMPLATE.md defaults (both true), and the
            # build tests must exercise the coverage gate exactly as CI and a
            # plain 'gradleInit init' do. With kover disabled here, a template
            # whose tests fall below the 50 percent ratchet passed locally and
            # failed in CI (kotlin-single without clikt, 45 percent).
            'enable_clikt': False,
            'enable_shadow': False,
            'enable_detekt': False,
            'enable_dokka': False,
            # Optional fields with defaults
            'company': 'Test Company',
            'author': 'Test Author',
            'description': 'Test project',
            'version_policy': '@pin',
            # Template-specific versions (for README.md)
            'ktor_version': '3.1.3',
            'springboot_version': '3.5.0',
            **kwargs
        }

        # Create template metadata with compiled cache
        from pathlib import Path
        import tempfile
        cache_dir = Path(tempfile.gettempdir()) / 'gradleInit_test_cache'
        cache_dir.mkdir(parents=True, exist_ok=True)
        from gradleInit import TemplateMetadata
        metadata = TemplateMetadata(template_path, cache_dir)

        # Generate project (correct parameter order: template_path, context, target_path, template_metadata)
        generator = ProjectGenerator(template_path, context, project_path, metadata)
        success = generator.generate()

        if not success:
            print(f"\n{'[ERROR]' * 70}")
            print(f"  GENERATION FAILED: {template_name} -> {project_name}")
            print(f"{'[ERROR]' * 70}")
            print(f"  Template: {template_path}")
            print(f"  Target: {project_path}")

            # Show generated settings.gradle.kts if it exists
            settings_file = project_path / "settings.gradle.kts"
            if settings_file.exists():
                print(f"\n-> Generated settings.gradle.kts:")
                print(settings_file.read_text()[:500])

            # Show template settings.gradle.kts
            template_settings = template_path / "settings.gradle.kts"
            if template_settings.exists():
                print(f"\n-> Template settings.gradle.kts:")
                print(template_settings.read_text()[:500])
        else:
            print(f"[OK] Project generated successfully")

        self.assertTrue(success, f"Failed to generate project {project_name}")
        self.assertTrue(project_path.exists(), f"Project directory not created: {project_path}")

        return project_path

    # A cold Gradle cache (new distribution, new Kotlin compiler, dependencies)
    # takes well over two minutes on the first build; 120 s made the first build
    # test of every new Gradle version fail with TimeoutExpired.
    GRADLE_TIMEOUT = 900

    def _run_gradle(self, project_path: Path, *tasks: str, timeout: int = GRADLE_TIMEOUT) -> subprocess.CompletedProcess:
        """
        Run Gradle tasks in project.

        Args:
            project_path: Path to project
            *tasks: Gradle tasks to run
            timeout: Timeout in seconds

        Returns:
            CompletedProcess result
        """
        print(f"\n{'-' * 70}")
        print(f"  RUNNING GRADLE: {' '.join(tasks)}")
        print(f"{'-' * 70}")
        print(f"-> Project: {project_path}")

        # Determine gradle wrapper command
        if os.name == 'nt':  # Windows
            gradle_cmd = str(project_path / 'gradlew.bat')
        else:
            gradle_cmd = './gradlew'

        # Make wrapper executable on Unix
        if os.name != 'nt':
            wrapper_path = project_path / 'gradlew'
            if wrapper_path.exists():
                os.chmod(wrapper_path, 0o755)

        cmd = [gradle_cmd, *tasks, '--no-daemon', '--console=plain']

        print(f"-> Command: {' '.join(cmd)}")

        try:
            result = subprocess.run(
                cmd,
                cwd=str(project_path),
                capture_output=True,
                text=True,
                timeout=timeout
            )
        except subprocess.TimeoutExpired as e:
            partial = e.stdout.decode(errors='replace') if isinstance(e.stdout, bytes) else (e.stdout or '')
            self.fail(f"Gradle did not finish within {timeout} s ({' '.join(tasks)}). "
                      f"A cold cache (new distribution or dependencies) needs one warm-up "
                      f"run; re-run the suite. Partial output:\n{partial[-2000:]}")

        if result.returncode != 0:
            print(f"\n{'[ERROR]' * 70}")
            print(f"  GRADLE BUILD FAILED (exit code {result.returncode})")
            print(f"{'[ERROR]' * 70}")
            print(f"\n--- STDOUT ---")
            print(result.stdout)
            print(f"\n--- STDERR ---")
            print(result.stderr)
            print(f"{'[ERROR]' * 70}\n")
        else:
            print(f"[OK] Gradle build succeeded")

        return result

    # ========================================================================
    # Test kotlin-single Template
    # ========================================================================

    def test_kotlin_single_generation(self):
        """Test kotlin-single template generation"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: kotlin-single - Generation")
        print(f"{'#' * 70}")

        project_path = self._generate_project('kotlin-single', 'test-kotlin-single')

        # Check essential files exist
        self.assertTrue((project_path / 'build.gradle.kts').exists())
        self.assertTrue((project_path / 'settings.gradle.kts').exists())
        self.assertTrue((project_path / 'gradle.properties').exists())
        self.assertTrue((project_path / 'gradle' / 'libs.versions.toml').exists())
        self.assertTrue((project_path / '.gitignore').exists())
        self.assertTrue((project_path / '.editorconfig').exists())

        # Check source files
        # Sources live in the package directory (group com.test -> com/test)
        main_kt = project_path / 'src' / 'main' / 'kotlin' / 'com' / 'test' / 'Main.kt'
        self.assertTrue(main_kt.exists())
        self.assertFalse((project_path / 'src' / 'main' / 'kotlin' / 'Main.kt').exists())

        # Check content was rendered (no {{ }} left)
        content = main_kt.read_text()
        self.assertNotIn('{{', content)
        self.assertNotIn('}}', content)
        self.assertIn('package com.test', content)
        self.assertIn('test-kotlin-single', content)

    def test_kotlin_single_gradle_build(self):
        """Test kotlin-single builds with Gradle"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: kotlin-single - Gradle Build")
        print(f"{'#' * 70}")
        project_path = self._generate_project('kotlin-single', 'build-kotlin-single')

        # Run gradle build
        result = self._run_gradle(project_path, 'build', '--info')

        self.assertEqual(result.returncode, 0, "Gradle build should succeed")
        self.assertIn('BUILD SUCCESSFUL', result.stdout)

        # Check build outputs
        build_dir = project_path / 'build'
        self.assertTrue(build_dir.exists())
        self.assertTrue((build_dir / 'classes').exists())

    def test_kotlin_single_gradle_test(self):
        """Test kotlin-single runs tests"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: kotlin-single - Gradle Test")
        print(f"{'#' * 70}")
        project_path = self._generate_project('kotlin-single', 'test-kotlin-single-tests')

        # Run gradle test
        result = self._run_gradle(project_path, 'test')

        self.assertEqual(result.returncode, 0, "Gradle test should succeed")

        # Check test reports
        test_report = project_path / 'build' / 'reports' / 'tests' / 'test' / 'index.html'
        self.assertTrue(test_report.exists(), "Test report should be generated")

        # ========================================================================
        # Test kotlin-multi Template
        # ========================================================================

    def test_kotlin_multi_generation(self):
        """Test kotlin-multi template generation"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: kotlin-multi - Generation")
        print(f"{'#' * 70}")
        project_path = self._generate_project('kotlin-multi', 'test-kotlin-multi')

        # Check multi-module structure
        self.assertTrue((project_path / 'buildSrc').exists())
        self.assertTrue((project_path / 'app').exists())
        self.assertTrue((project_path / 'lib').exists())

        # Check buildSrc
        self.assertTrue((project_path / 'buildSrc' / 'build.gradle.kts').exists())
        self.assertTrue((project_path / 'buildSrc' / 'src' / 'main' / 'kotlin' /
                         'kotlin-common-conventions.gradle.kts').exists())

        # Check modules
        self.assertTrue((project_path / 'app' / 'build.gradle.kts').exists())
        self.assertTrue((project_path / 'lib' / 'build.gradle.kts').exists())

        # Check settings includes modules
        settings = (project_path / 'settings.gradle.kts').read_text()
        self.assertIn('include("app")', settings)
        self.assertIn('include("lib")', settings)

    def test_kotlin_multi_gradle_build(self):
        """Test kotlin-multi builds with Gradle"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: kotlin-multi - Gradle Build")
        print(f"{'#' * 70}")
        project_path = self._generate_project('kotlin-multi', 'build-kotlin-multi')

        # The wrapper is generated in a scratch project (independent of buildSrc),
        # so it is only missing when no 'gradle' is installed or the distribution
        # could not be fetched. Then there is nothing to build with.
        gradlew = project_path / ('gradlew.bat' if os.name == 'nt' else 'gradlew')
        if not gradlew.exists():
            self.skipTest("no Gradle wrapper (gradle not installed or distribution unavailable)")

        # Run gradle build (builds all modules)
        result = self._run_gradle(project_path, 'build')

        self.assertEqual(result.returncode, 0, "Gradle build should succeed")

        # Check both modules built
        self.assertTrue((project_path / 'app' / 'build' / 'classes').exists())
        self.assertTrue((project_path / 'lib' / 'build' / 'classes').exists())

    def test_kotlin_multi_app_depends_on_lib(self):
        """Test app module can use lib module"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: kotlin-multi - Module Dependencies")
        print(f"{'#' * 70}")
        project_path = self._generate_project('kotlin-multi', 'deps-kotlin-multi')

        # The wrapper is generated in a scratch project (independent of buildSrc),
        # so it is only missing when no 'gradle' is installed or the distribution
        # could not be fetched. Then there is nothing to build with.
        gradlew = project_path / ('gradlew.bat' if os.name == 'nt' else 'gradlew')
        if not gradlew.exists():
            self.skipTest("no Gradle wrapper (gradle not installed or distribution unavailable)")

        # Build and run app
        result = self._run_gradle(project_path, ':app:build')

        self.assertEqual(result.returncode, 0, "App should build with lib dependency")

        # ========================================================================
        # Test springboot Template
        # ========================================================================

    def test_springboot_generation(self):
        """Test springboot template generation"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: springboot - Generation")
        print(f"{'#' * 70}")
        project_path = self._generate_project(
            'springboot',
            'test-springboot',
            spring_modules=['web', 'data-jpa']
        )

        # Check Spring Boot files
        build_gradle = (project_path / 'build.gradle.kts').read_text()
        # With libs.versions.toml, we use alias() syntax
        self.assertIn('alias(libs.plugins.spring.boot)', build_gradle)
        self.assertIn('libs.spring.boot', build_gradle)  # Check for libs reference
        self.assertIn('libs.kotlin.reflect', build_gradle)

        # Check application files
        pkg_dir = project_path / 'src' / 'main' / 'kotlin' / 'com' / 'test'
        self.assertTrue((pkg_dir / 'Application.kt').exists())
        self.assertTrue((pkg_dir / 'HelloController.kt').exists())
        self.assertTrue((project_path / 'src' / 'main' / 'resources' / 'application.properties').exists())

    def test_springboot_gradle_build(self):
        """Test springboot builds with Gradle"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: springboot - Gradle Build")
        print(f"{'#' * 70}")
        project_path = self._generate_project(
            'springboot',
            'build-springboot',
            spring_modules=['web']
        )

        # Run gradle build
        result = self._run_gradle(project_path, 'build')

        self.assertEqual(result.returncode, 0, "Spring Boot build should succeed")

        # Check Spring Boot jar was created
        jar_file = list((project_path / 'build' / 'libs').glob('*.jar'))
        self.assertTrue(len(jar_file) > 0, "Spring Boot jar should be created")

        # ========================================================================
        # Test ktor Template
        # ========================================================================

    def test_ktor_generation(self):
        """Test ktor template generation"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: ktor - Generation")
        print(f"{'#' * 70}")
        project_path = self._generate_project(
            'ktor',
            'test-ktor',
            ktor_features=['serialization', 'auth']
        )

        # Check Ktor files
        build_gradle = (project_path / 'build.gradle.kts').read_text()
        # With libs.versions.toml, we use alias() syntax
        self.assertIn('alias(libs.plugins.ktor)', build_gradle)
        self.assertIn('libs.ktor.server', build_gradle)  # Check for libs reference
        self.assertIn('libs.logback', build_gradle)

        # Check application file
        app_file = project_path / 'src' / 'main' / 'kotlin' / 'com' / 'test' / 'Application.kt'
        self.assertTrue(app_file.exists())

        app_content = app_file.read_text()
        self.assertIn('fun Application.module()', app_content)
        self.assertIn('routing', app_content)

    def test_ktor_gradle_build(self):
        """Test ktor builds with Gradle"""
        print(f"\n\n{'#' * 70}")
        print(f"  TEST: ktor - Gradle Build")
        print(f"{'#' * 70}")
        project_path = self._generate_project(
            'ktor',
            'build-ktor',
            ktor_features=['serialization']
        )

        # Run gradle build
        result = self._run_gradle(project_path, 'build')

        self.assertEqual(result.returncode, 0, "Ktor build should succeed")

        # ============================================================================
        # Integration Tests
        # ============================================================================


class TestIntegration(unittest.TestCase):
    """Integration tests for complete workflow"""

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="gradleInit_integration_"))
        self.paths = GradleInitPaths(self.temp_dir / '.gradleInit')
        self.paths.ensure_structure()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_template_repository_manager_finds_github_url(self):
        """Test that TemplateRepositoryManager can handle GitHub URLs"""
        manager = TemplateRepositoryManager(self.paths)

        # This should download and cache the template
        github_url = "https://github.com/stotz/gradleInitTemplates/tree/main/kotlin-single"

        # Note: This will actually download from GitHub in CI
        # In production tests, you might want to mock this
        template_path = manager.find_template(github_url)

        # Should either find it or return None (if offline)
        # For now, just check the method doesn't crash
        self.assertIsInstance(template_path, (Path, type(None)))

    def test_template_repository_manager_finds_simple_name(self):
        """Test finding template by simple name"""
        manager = TemplateRepositoryManager(self.paths)

        # Ensure official templates
        manager.ensure_official_templates()

        # Try to find by name
        template_path = manager.find_template('kotlin-single')

        # Should find it or return None
        self.assertIsInstance(template_path, (Path, type(None)))


# ============================================================================
# Jinja2 Features Tests
# ============================================================================

@unittest.skip("Tests use outdated ProjectGenerator API - needs refactoring")
class TestJinja2Features(unittest.TestCase):
    """Test Jinja2 template features"""

    def test_datetime_functions(self):
        """Test datetime functions in templates"""
        with tempfile.TemporaryDirectory() as temp_dir:
            template_dir = Path(temp_dir) / "test_template"
            template_dir.mkdir(parents=True)
            
            # Create test template
            test_file = template_dir / "test.txt"
            test_file.write_text("""
Current year: {{ now().year }}
Current month: {{ now().month }}
Formatted: {{ now().strftime('%Y-%m-%d') }}
""")
            
            # Generate
            paths = GradleInitPaths(temp_dir)
            context = {
                'project_name': 'test',
                'group': 'com.test',
                'version': '1.0.0'
            }
            
            gen = ProjectGenerator(template_dir, paths, context)
            output_dir = Path(temp_dir) / "output"
            gen._render_file(test_file, output_dir / "test.txt", context)
            
            # Verify
            result = (output_dir / "test.txt").read_text()
            self.assertIn("Current year:", result)
            self.assertNotIn("{{ now()", result)
            self.assertNotIn("now().year", result)

    def test_env_function(self):
        """Test environment variable access in templates"""
        with tempfile.TemporaryDirectory() as temp_dir:
            template_dir = Path(temp_dir) / "test_template"
            template_dir.mkdir(parents=True)
            
            # Set test environment variable
            os.environ['TEST_VAR'] = 'test_value'
            
            # Create test template
            test_file = template_dir / "test.txt"
            test_file.write_text("""
Test var: {{ env('TEST_VAR', 'default') }}
Missing: {{ env('MISSING_VAR', 'default') }}
""")
            
            # Generate
            paths = GradleInitPaths(temp_dir)
            context = {
                'project_name': 'test',
                'group': 'com.test',
                'version': '1.0.0'
            }
            
            gen = ProjectGenerator(template_dir, paths, context)
            output_dir = Path(temp_dir) / "output"
            gen._render_file(test_file, output_dir / "test.txt", context)
            
            # Verify
            result = (output_dir / "test.txt").read_text()
            self.assertIn("Test var: test_value", result)
            self.assertIn("Missing: default", result)
            
            # Cleanup
            del os.environ['TEST_VAR']

    def test_datetime_filters(self):
        """Test datetime formatting filters"""
        with tempfile.TemporaryDirectory() as temp_dir:
            template_dir = Path(temp_dir) / "test_template"
            template_dir.mkdir(parents=True)
            
            # Create test template
            test_file = template_dir / "test.txt"
            test_file.write_text("""
Timestamp: {{ timestamp }}
Date: {{ timestamp | date }}
Time: {{ timestamp | time }}
Custom: {{ timestamp | datetime('%Y/%m/%d') }}
""")
            
            # Generate
            paths = GradleInitPaths(temp_dir)
            context = {
                'project_name': 'test',
                'group': 'com.test',
                'version': '1.0.0'
            }
            
            gen = ProjectGenerator(template_dir, paths, context)
            output_dir = Path(temp_dir) / "output"
            gen._render_file(test_file, output_dir / "test.txt", context)
            
            # Verify
            result = (output_dir / "test.txt").read_text()
            self.assertIn("Timestamp:", result)
            self.assertIn("Date:", result)
            self.assertIn("Time:", result)
            self.assertIn("Custom:", result)
            # Should contain formatted date like YYYY-MM-DD
            import re
            self.assertTrue(re.search(r'\d{4}-\d{2}-\d{2}', result))

    def test_config_function(self):
        """Test config() function in templates"""
        with tempfile.TemporaryDirectory() as temp_dir:
            template_dir = Path(temp_dir) / "test_template"
            template_dir.mkdir(parents=True)
            
            # Create test template
            test_file = template_dir / "test.txt"
            test_file.write_text("""
Author: {{ config('custom.author', 'Unknown') }}
Company: {{ config('custom.company', 'N/A') }}
Missing: {{ config('custom.missing', 'default') }}
""")
            
            # Generate with custom config
            paths = GradleInitPaths(temp_dir)
            context = {
                'project_name': 'test',
                'group': 'com.test',
                'version': '1.0.0',
                'custom': {
                    'author': 'Test Author',
                    'company': 'Test Company'
                }
            }
            
            gen = ProjectGenerator(template_dir, paths, context)
            output_dir = Path(temp_dir) / "output"
            gen._render_file(test_file, output_dir / "test.txt", context)
            
            # Verify
            result = (output_dir / "test.txt").read_text()
            self.assertIn("Author: Test Author", result)
            self.assertIn("Company: Test Company", result)
            self.assertIn("Missing: default", result)

    def test_naming_convention_filters(self):
        """Test naming convention filters"""
        with tempfile.TemporaryDirectory() as temp_dir:
            template_dir = Path(temp_dir) / "test_template"
            template_dir.mkdir(parents=True)
            
            # Create test template
            test_file = template_dir / "test.txt"
            test_file.write_text("""
camelCase: {{ project_name | camelCase }}
PascalCase: {{ project_name | PascalCase }}
snake_case: {{ project_name | snake_case }}
kebab-case: {{ project_name | kebab_case }}
""")
            
            # Generate
            paths = GradleInitPaths(temp_dir)
            context = {
                'project_name': 'my_test_app',
                'group': 'com.test',
                'version': '1.0.0'
            }
            
            gen = ProjectGenerator(template_dir, paths, context)
            output_dir = Path(temp_dir) / "output"
            gen._render_file(test_file, output_dir / "test.txt", context)
            
            # Verify
            result = (output_dir / "test.txt").read_text()
            self.assertIn("camelCase: myTestApp", result)
            self.assertIn("PascalCase: MyTestApp", result)
            self.assertIn("snake_case: my_test_app", result)
            self.assertIn("kebab-case: my-test-app", result)


# ============================================================================
# Performance Tests
# ============================================================================

class TestPerformance(unittest.TestCase):
    """Performance tests for generation speed"""

    def test_generation_speed(self):
        """Test that project generation completes in reasonable time"""
        temp_dir = Path(tempfile.mkdtemp())

        try:
            # Clone templates
            templates_dir = temp_dir / "templates"
            result = subprocess.run(
                ['git', 'clone', '--depth', '1',
                 'https://github.com/stotz/gradleInitTemplates.git',
                 str(templates_dir)],
                capture_output=True,
                text=True,
                timeout=30
            )

            if result.returncode != 0:
                self.skipTest("Could not clone templates")

            # Generate project
            template_path = templates_dir / 'kotlin-single'
            project_path = temp_dir / 'test-project'

            context = {
                'project_name': 'test-project',
                'group': 'com.test',
                'version': '1.0.0',
                'kotlin_version': gradleInit.DEFAULT_PROJECT_DEFAULTS['kotlin_version'],
                'gradle_version': gradleInit.DEFAULT_PROJECT_DEFAULTS['gradle_version'],
                'jdk_version': installed_java_major() or int(gradleInit.DEFAULT_PROJECT_DEFAULTS['jdk_version']),
                'vendor': 'Test Vendor',
                'date': '2025-11-15',
                # Feature flags (kover/sbom come from the TEMPLATE.md defaults)
                'enable_clikt': False,
                'enable_shadow': False,
                'enable_detekt': False,
                'enable_dokka': False,
                # Optional fields with defaults
                'company': 'Test Company',
                'author': 'Test Author',
                'description': 'Test project',
                'version_policy': '@pin'
            }

            # Create template metadata with cache
            from gradleInit import TemplateMetadata
            cache_dir = temp_dir / 'cache'
            cache_dir.mkdir(parents=True, exist_ok=True)
            metadata = TemplateMetadata(template_path, cache_dir)

            start = time.time()
            generator = ProjectGenerator(template_path, context, project_path, metadata)
            success = generator.generate()
            elapsed = time.time() - start

            self.assertTrue(success)
            self.assertLess(elapsed, 15.0, "Generation should complete in under 15 seconds")

        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)


class TestStaleConfigGeneration(unittest.TestCase):
    """End-to-end: a ~/.gradleInit/config without usable version defaults must
    still produce a valid project. Two failure modes are covered:
      - 'strip': the version keys are absent (config written by an older release).
      - 'blank': the version keys exist but are empty (get_config_default returns
                 the empty value, not the fallback).
    For kotlin, jdk and gradle, neither must end up empty.

    This drives the real CLI path (ContextBuilder + config + fallbacks). The older
    TestTemplateGeneration hand-builds the context with the versions already set,
    so it never exercised this bug.
    """

    TEMPLATES = ['kotlin-single', 'kotlin-multi', 'ktor', 'springboot', 'kotlin-javaFX', 'java-library', 'java-single', 'kotlin-library']
    VERSION_KEYS = ('kotlin_version', 'jdk_version', 'gradle_version')

    @classmethod
    def setUpClass(cls):
        cls.workdir = Path(tempfile.mkdtemp(prefix='gradleInit_stale_'))
        # Prefer a local sibling checkout; otherwise clone the public templates.
        sibling = Path(gradleinit_path).resolve().parent.parent / 'gradleInitTemplates'
        if (sibling / 'ktor' / 'gradle' / 'libs.versions.toml').exists():
            cls.templates_src = sibling
        else:
            clone = cls.workdir / 'templates_src'
            result = subprocess.run(
                ['git', 'clone', '--depth', '1',
                 'https://github.com/stotz/gradleInitTemplates.git', str(clone)],
                capture_output=True, text=True)
            if result.returncode != 0:
                raise unittest.SkipTest(f"templates unavailable: {result.stderr}")
            cls.templates_src = clone

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def _make_home(self, mode):
        """Create a HOME with a config whose version defaults are unusable.

        mode='strip' removes the version keys; mode='blank' sets them to "".
        """
        import re
        home = Path(tempfile.mkdtemp(prefix='home_', dir=self.workdir))
        env = os.environ.copy()
        env['HOME'] = str(home)
        env['USERPROFILE'] = str(home)  # Windows
        subprocess.run([sys.executable, gradleinit_path, '--version'],
                       env=env, capture_output=True, text=True, timeout=120)
        config = home / '.gradleInit' / 'config'
        self.assertTrue(config.exists(), 'default config was not created')
        text = config.read_text(encoding='utf-8')
        for key in self.VERSION_KEYS:
            if mode == 'strip':
                text = re.sub(r'(?m)^\s*%s\s*=.*\n' % key, '', text)
            else:  # blank
                text = re.sub(r'(?m)^(\s*%s\s*=\s*).*$' % key, r'\1""', text)
        config.write_text(text, encoding='utf-8')
        official = home / '.gradleInit' / 'templates' / 'official'
        official.mkdir(parents=True, exist_ok=True)
        for child in self.templates_src.iterdir():
            if child.is_dir() and child.name != '.git':
                shutil.copytree(child, official / child.name)
        return home, env

    def _run_init(self, env, projects_dir, template, project_name):
        # --no-interactive: the fresh HOME has no modules, and the module
        # prompt must not be reached (on Windows isatty() is True even for
        # stdin=DEVNULL, so the prompt would be shown and die with EOFError).
        return subprocess.run(
            [sys.executable, gradleinit_path, 'init', project_name,
             '--template', template, '--group', 'com.test', '--no-interactive'],
            cwd=str(projects_dir), env=env,
            capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=300)

    def _check_all_templates(self, mode):
        import re
        home, env = self._make_home(mode)
        projects = home / 'projects'
        projects.mkdir()
        for template in self.TEMPLATES:
            with self.subTest(mode=mode, template=template):
                name = 'P_' + template.replace('-', '_')
                result = self._run_init(env, projects, template, name)
                catalog = projects / name / 'gradle' / 'libs.versions.toml'
                self.assertTrue(
                    catalog.exists(),
                    f"[{mode}/{template}] catalog missing.\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
                empty = gradleInit.find_empty_catalog_versions(catalog)
                self.assertEqual(
                    [], empty,
                    f"[{mode}/{template}] empty catalog version(s) {empty}")
                self.assertIn(
                    'created successfully', result.stdout,
                    f"[{mode}/{template}] init did not report success.\nSTDOUT:\n{result.stdout}")
                # gradle_version is not rendered into the catalog; it drives the
                # wrapper. Verify it resolved to a non-empty version.
                gradle = re.search(r'Using Gradle version:\s*(\S+)', result.stdout)
                self.assertIsNotNone(
                    gradle, f"[{mode}/{template}] no resolved Gradle version in output")
                self.assertRegex(
                    gradle.group(1), r'^\d+\.\d+',
                    f"[{mode}/{template}] empty/invalid Gradle version")

    def test_missing_version_keys(self):
        self._check_all_templates('strip')

    def test_blank_version_keys(self):
        self._check_all_templates('blank')

    def test_versions_fall_back_to_managed_defaults(self):
        import re
        # 'blank' is the stricter case (key present but empty).
        home, env = self._make_home('blank')
        projects = home / 'projects'
        projects.mkdir()
        result = self._run_init(env, projects, 'ktor', 'Probe')
        catalog = (projects / 'Probe' / 'gradle' / 'libs.versions.toml').read_text(encoding='utf-8')
        defaults = gradleInit.DEFAULT_PROJECT_DEFAULTS
        kotlin = re.search(r'(?m)^kotlin\s*=\s*"([^"]*)"', catalog)
        jdk = re.search(r'(?m)^jdk\s*=\s*"([^"]*)"', catalog)
        gradle = re.search(r'Using Gradle version:\s*(\S+)', result.stdout)
        self.assertIsNotNone(kotlin)
        self.assertIsNotNone(jdk)
        self.assertIsNotNone(gradle)
        self.assertEqual(kotlin.group(1), defaults['kotlin_version'])
        self.assertEqual(jdk.group(1), defaults['jdk_version'])
        self.assertEqual(gradle.group(1), defaults['gradle_version'])

    def test_jdk_hint_in_catalog_is_scanned(self):
        """The rich jdk hint lives in gradle/libs.versions.toml. The scanner must
        pick up its default and regex even though gradle/ is otherwise pruned
        (only gradle/wrapper is skipped)."""
        cache = Path(tempfile.mkdtemp(dir=self.workdir))
        md = gradleInit.TemplateMetadata(self.templates_src / 'ktor', cache)
        args = {a.context_key: a for a in md.get_arguments()}
        self.assertIn('jdk_version', args)
        self.assertEqual(args['jdk_version'].default, '25')
        hints = {h.name: h for h in md.get_template_hints()}
        self.assertEqual(hints['jdk_version'].regex_pattern, '24|25')


class TestCatalogGuard(unittest.TestCase):
    """Guard against generating a version catalog with empty versions."""

    def _write_catalog(self, body: str) -> Path:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        catalog = tmp / 'libs.versions.toml'
        catalog.write_text(body, encoding='utf-8')
        return catalog

    def test_detects_empty_version(self):
        catalog = self._write_catalog(
            '[versions]\n'
            'kotlin = ""\n'
            'junit = "6.1.0"\n\n'
            '[plugins]\n'
            'kotlin-jvm = { id = "org.jetbrains.kotlin.jvm", version.ref = "kotlin" }\n'
        )
        self.assertEqual(gradleInit.find_empty_catalog_versions(catalog), ['kotlin'])

    def test_accepts_all_present(self):
        catalog = self._write_catalog(
            '[versions]\n'
            'kotlin = "2.4.0"\n'
            'junit = "6.1.0"\n'
        )
        self.assertEqual(gradleInit.find_empty_catalog_versions(catalog), [])

    def test_missing_catalog_is_ok(self):
        self.assertEqual(
            gradleInit.find_empty_catalog_versions(Path('/no/such/libs.versions.toml')),
            [])

    def test_default_kotlin_version_is_set(self):
        kotlin = gradleInit.DEFAULT_PROJECT_DEFAULTS['kotlin_version']
        self.assertTrue(kotlin)
        self.assertRegex(kotlin, r'^\d+\.\d+')

class TestDependenciesAndCache(unittest.TestCase):
    """PyYAML must be a required dependency, and the compiled cache must rebuild
    itself when the tool version changes."""

    def test_pyyaml_is_required(self):
        self.assertIn('yaml', gradleInit.REQUIRED_PACKAGES)
        self.assertEqual(gradleInit.REQUIRED_PACKAGES['yaml'], 'pyyaml')
        self.assertNotIn('yaml', gradleInit.OPTIONAL_PACKAGES)

    def _paths(self, base):
        return gradleInit.GradleInitPaths(base_dir=base / '.gradleInit')

    def test_cache_rebuilt_on_version_change(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        paths = self._paths(base)
        paths.ensure_structure()  # writes current stamp
        stale = paths.compiled_templates / 'ktor' / 'build.gradle.kts'
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text('stale', encoding='utf-8')
        (paths.cache_dir / '.tool_version').write_text('0.0.0', encoding='utf-8')

        paths2 = self._paths(base)
        paths2.ensure_structure()
        self.assertFalse(stale.exists(), 'stale compiled cache was not cleared')
        self.assertTrue(paths2.cache_rebuilt)
        self.assertEqual(
            (paths2.cache_dir / '.tool_version').read_text(encoding='utf-8').strip(),
            gradleInit.SCRIPT_VERSION)

    def test_cache_not_rebuilt_when_current(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        self._paths(base).ensure_structure()
        paths2 = self._paths(base)
        paths2.ensure_structure()
        self.assertFalse(paths2.cache_rebuilt)

class TestVersionsForceLatest(unittest.TestCase):
    """versions --latest must force literal entries to newest and never touch
    templated placeholder values ({{ ... }})."""

    CATALOG = (
        '[versions]\n'
        '# JDK version for toolchain\n'
        'jdk = "{{ @@03|(24|25)|JDK version=25@@jdk_version }}"\n'
        '# https://mvnrepository.com/artifact/org.jetbrains.kotlin/kotlin-stdlib {{ version_policy }}\n'
        'kotlin = "{{ kotlin_version }}"\n'
        '# https://mvnrepository.com/artifact/io.ktor/ktor-server-core-jvm {{ version_policy }}\n'
        'ktor = "3.5.0"\n'
    )

    class _StubMaven:
        def get_versions(self, g, a, limit=1, include_prerelease=False):
            return ["9.9.9"]
        def get_version_info(self, g, a):
            return {"version": "9.9.9", "age_hours": 1000.0}
        def get_latest_version(self, g, a):
            return "9.9.9"
        def get_matching_version(self, g, a, ct, cv, cur):
            return "9.9.9"

    def _catalog(self):
        f = Path(tempfile.mkdtemp()) / 'libs.versions.toml'
        f.write_text(self.CATALOG, encoding='utf-8')
        self.addCleanup(shutil.rmtree, f.parent, ignore_errors=True)
        return f

    def _status(self, results):
        return {r['name']: r['status'] for r in results}

    def test_without_latest_literal_is_pinned(self):
        mgr = gradleInit.VersionManager(self._catalog())
        st = self._status(mgr.check_updates(self._StubMaven(), force_latest=False))
        self.assertEqual(st['ktor'], 'PINNED')          # {{ version_policy }} -> implicit pin
        self.assertEqual(st['kotlin'], 'TEMPLATED')     # placeholder value, never touched
        self.assertEqual(st['jdk'], 'TEMPLATED')

    def test_with_latest_updates_literal_only(self):
        cat = self._catalog()
        mgr = gradleInit.VersionManager(cat)
        results = mgr.check_updates(self._StubMaven(), include_recent=True, force_latest=True)
        st = self._status(results)
        self.assertEqual(st['ktor'], 'UPDATE')
        self.assertEqual(st['kotlin'], 'TEMPLATED')
        self.assertEqual(st['jdk'], 'TEMPLATED')
        # apply and confirm placeholders survive
        for r in results:
            if r['status'] == 'UPDATE':
                mgr.update_version(r['name'], r['latest'])
        txt = cat.read_text(encoding='utf-8')
        self.assertIn('ktor = "9.9.9"', txt)
        self.assertIn('kotlin = "{{ kotlin_version }}"', txt)
        self.assertIn('@@jdk_version', txt)

class TestVersionPolicyResolution(unittest.TestCase):
    """--version_policy must take effect (explicit > --latest > default @pin),
    accept friendly aliases, and reject invalid values."""

    def test_normalize(self):
        self.assertEqual(gradleInit.normalize_version_policy('@*'), '@*')
        self.assertEqual(gradleInit.normalize_version_policy('*'), '@*')
        self.assertEqual(gradleInit.normalize_version_policy('pin'), '@pin')
        self.assertEqual(gradleInit.normalize_version_policy('latest'), '@*')
        self.assertEqual(gradleInit.normalize_version_policy('minor'), '@^')
        self.assertEqual(gradleInit.normalize_version_policy('patch'), '@~')
        self.assertEqual(gradleInit.normalize_version_policy('@^1.2.3'), '@^1.2.3')
        self.assertEqual(gradleInit.normalize_version_policy('>=1.0.0'), '@>=1.0.0')
        self.assertIsNone(gradleInit.normalize_version_policy('garbage'))
        self.assertIsNone(gradleInit.normalize_version_policy(''))
        self.assertIsNone(gradleInit.normalize_version_policy(None))

    def _ns(self, **kw):
        import argparse
        n = argparse.Namespace()
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    def test_resolve_precedence(self):
        # explicit --version_policy wins over --latest
        self.assertEqual(gradleInit.resolve_version_policy(self._ns(version_policy='@^', latest=True)), '@^')
        # --latest -> @*
        self.assertEqual(gradleInit.resolve_version_policy(self._ns(version_policy=None, latest=True)), '@*')
        # default -> @pin
        self.assertEqual(gradleInit.resolve_version_policy(self._ns(version_policy=None, latest=False)), '@pin')
        # friendly alias
        self.assertEqual(gradleInit.resolve_version_policy(self._ns(version_policy='latest', latest=False)), '@*')
        # invalid explicit -> None (handler turns this into an error)
        self.assertIsNone(gradleInit.resolve_version_policy(self._ns(version_policy='nope', latest=False)))

class TestLineEndings(unittest.TestCase):
    """gradleInit must never write CRLF: generated files are LF, and rewriting an
    existing file must not flip LF to CRLF (Path.write_text does that on Windows)."""

    def _tmp(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        return d

    def test_write_text_lf_normalizes(self):
        f = self._tmp() / 'out.txt'
        gradleInit.write_text_lf(f, 'a\r\nb\rc\nd')
        self.assertEqual(f.read_bytes(), b'a\nb\nc\nd')

    def test_update_version_keeps_lf(self):
        f = self._tmp() / 'libs.versions.toml'
        f.write_bytes(b'[versions]\n'
                      b'# https://mvnrepository.com/artifact/io.ktor/ktor-server-core-jvm @*\n'
                      b'ktor = "3.5.0"\n')
        gradleInit.VersionManager(f).update_version('ktor', '3.5.1')
        data = f.read_bytes()
        self.assertNotIn(b'\r\n', data)
        self.assertIn(b'ktor = "3.5.1"', data)

    def test_update_version_converts_crlf_to_lf(self):
        f = self._tmp() / 'libs.versions.toml'
        f.write_bytes(b'[versions]\r\n'
                      b'# https://mvnrepository.com/artifact/io.ktor/ktor-server-core-jvm @*\r\n'
                      b'ktor = "3.5.0"\r\n')
        gradleInit.VersionManager(f).update_version('ktor', '3.5.1')
        data = f.read_bytes()
        self.assertNotIn(b'\r', data)
        self.assertIn(b'ktor = "3.5.1"', data)

    def test_no_raw_write_text_in_source(self):
        # Guard: every text write must go through write_text_lf (the .cmd shim
        # writes bytes explicitly and is exempt).
        src = Path(gradleInit.__file__).read_text(encoding='utf-8')
        offenders = [ln.strip() for ln in src.splitlines()
                     if '.write_text(' in ln and not ln.strip().startswith('#')
                     and 'Path.write_text()' not in ln]
        self.assertEqual(offenders, [], f"raw write_text found: {offenders}")

class TestPluginPortalResolution(unittest.TestCase):
    """Entries with a plugins.gradle.org URL must resolve against the Plugin
    Portal resolver, not Maven Central (which may carry stale mirrors)."""

    CATALOG = (
        '[versions]\n'
        '# https://plugins.gradle.org/plugin/org.cyclonedx.bom @*\n'
        'cyclonedx = "3.3.0"\n'
        '# https://mvnrepository.com/artifact/io.ktor/ktor-server-core-jvm @*\n'
        'ktor = "3.5.1"\n'
    )

    class _Stub:
        def __init__(self, v): self.v = v
        def get_versions(self, g, a, limit=1, include_prerelease=False): return [self.v]
        def get_version_info(self, g, a): return {"version": self.v, "age_hours": 1000.0}
        def get_latest_version(self, g, a): return self.v
        def get_matching_version(self, g, a, ct, cv, cur): return self.v

    def _manager(self):
        f = Path(tempfile.mkdtemp()) / 'libs.versions.toml'
        f.write_text(self.CATALOG, encoding='utf-8')
        self.addCleanup(shutil.rmtree, f.parent, ignore_errors=True)
        return gradleInit.VersionManager(f)

    def test_coords_for_portal_url(self):
        mgr = self._manager()
        self.assertEqual(
            mgr.extract_artifact_coords('https://plugins.gradle.org/plugin/org.cyclonedx.bom'),
            ('org.cyclonedx.bom', 'org.cyclonedx.bom.gradle.plugin'))
        self.assertEqual(
            mgr.extract_artifact_coords('https://mvnrepository.com/artifact/io.ktor/ktor-server-core-jvm'),
            ('io.ktor', 'ktor-server-core-jvm'))

    def test_each_entry_uses_its_resolver(self):
        res = self._manager().check_updates(
            self._Stub("7.7.7"), include_recent=True, plugin_portal=self._Stub("9.9.9"))
        latest = {r['name']: r['latest'] for r in res}
        self.assertEqual(latest['cyclonedx'], '9.9.9')  # portal resolver
        self.assertEqual(latest['ktor'], '7.7.7')       # maven central resolver

    def test_portal_entry_skips_without_portal_resolver(self):
        res = self._manager().check_updates(
            self._Stub("7.7.7"), include_recent=True, plugin_portal=None)
        by = {r['name']: r for r in res}
        self.assertEqual(by['cyclonedx']['status'], 'SKIP')
        self.assertIn('Plugin Portal', by['cyclonedx']['message'])
        self.assertEqual(by['ktor']['status'], 'UPDATE')

    MODULES_DIR = Path(__file__).parent.parent / 'gradleInitModules'

    @unittest.skipUnless((MODULES_DIR / 'resolvers' / 'gradle_plugin_portal.py').exists(),
                         'gradleInitModules not present as sibling')
    def test_portal_module_subclass(self):
        import importlib.util
        base = self.MODULES_DIR / 'resolvers'
        spec_m = importlib.util.spec_from_file_location('resolvers.maven_central',
                                                        base / 'maven_central.py')
        mc = importlib.util.module_from_spec(spec_m)
        import sys as _sys
        _sys.modules['resolvers.maven_central'] = mc
        spec_m.loader.exec_module(mc)
        spec_p = importlib.util.spec_from_file_location('resolvers.gradle_plugin_portal',
                                                        base / 'gradle_plugin_portal.py')
        gp = importlib.util.module_from_spec(spec_p)
        spec_p.loader.exec_module(gp)
        pp = gp.GradlePluginPortal(cache_dir=Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, pp.cache_dir, ignore_errors=True)
        self.assertEqual(pp.get_name(), 'Gradle Plugin Portal')
        self.assertEqual(
            pp._build_metadata_url('org.cyclonedx.bom', 'org.cyclonedx.bom.gradle.plugin'),
            'https://plugins.gradle.org/m2/org/cyclonedx/bom/'
            'org.cyclonedx.bom.gradle.plugin/maven-metadata.xml')
        self.assertIsNone(pp._fetch_via_search_api('x', 'y'))

class TestStaleSourceDetection(unittest.TestCase):
    """A registry whose newest release is OLDER than our current version is a
    stale mirror and must be flagged; plugin markers get a Portal cross-check."""

    class _Maven:
        def get_versions(self, g, a, limit=1, include_prerelease=False):
            return [] if g == 'org.gone' else ["1.4.0"]
        def get_version_info(self, g, a): return {"version": "1.4.0", "age_hours": 40000.0}
        def get_latest_version(self, g, a): return "1.4.0"
        def get_matching_version(self, g, a, ct, cv, cur): return "1.4.0"

    class _Portal:
        def get_latest_version(self, g, a): return "3.3.0"

    def _mgr(self, catalog):
        f = Path(tempfile.mkdtemp()) / 'libs.versions.toml'
        f.write_text(catalog, encoding='utf-8')
        self.addCleanup(shutil.rmtree, f.parent, ignore_errors=True)
        return gradleInit.VersionManager(f)

    def test_stale_mirror_flagged(self):
        res = self._mgr('[versions]\n'
                        '# https://mvnrepository.com/artifact/org.x/lib @*\n'
                        'lib = "3.3.0"\n').check_updates(
            self._Maven(), include_recent=True, plugin_portal=self._Portal())
        self.assertEqual(res[0]['status'], 'STALE_SOURCE')
        self.assertIn('stale mirror', res[0]['message'])

    def test_stale_plugin_marker_gets_portal_hint(self):
        res = self._mgr('[versions]\n'
                        '# https://mvnrepository.com/artifact/org.x.bom/org.x.bom.gradle.plugin @*\n'
                        'plug = "3.3.0"\n').check_updates(
            self._Maven(), include_recent=True, plugin_portal=self._Portal())
        self.assertEqual(res[0]['status'], 'STALE_SOURCE')
        self.assertIn('https://plugins.gradle.org/plugin/org.x.bom', res[0]['message'])

    def test_not_found_marker_gets_portal_hint(self):
        res = self._mgr('[versions]\n'
                        '# https://mvnrepository.com/artifact/org.gone/org.gone.gradle.plugin @*\n'
                        'plug = "3.1.5"\n').check_updates(
            self._Maven(), include_recent=True, plugin_portal=self._Portal())
        self.assertEqual(res[0]['status'], 'NOT_FOUND')
        self.assertIn('https://plugins.gradle.org/plugin/org.gone', res[0]['message'])

    def test_normal_update_not_flagged(self):
        class Newer(self._Maven):
            def get_versions(self, g, a, limit=1, include_prerelease=False): return ["9.9.9"]
            def get_version_info(self, g, a): return {"version": "9.9.9", "age_hours": 1000.0}
            def get_latest_version(self, g, a): return "9.9.9"
        res = self._mgr('[versions]\n'
                        '# https://mvnrepository.com/artifact/org.x/lib @*\n'
                        'lib = "3.3.0"\n').check_updates(
            Newer(), include_recent=True, plugin_portal=None)
        self.assertEqual(res[0]['status'], 'UPDATE')

class TestAuditSources(unittest.TestCase):
    """versions --audit-sources: cross-check both registries, catching stale
    mirrors even when the local version is itself outdated."""

    class _Maven:
        def get_latest_version(self, g, a):
            return {'io.ktor': '3.5.1', 'org.cyclonedx.bom': '1.4.0',
                    'org.old': '2.0.0'}.get(g)

    class _Portal:
        def get_latest_version(self, g, a):
            return {'org.cyclonedx.bom': '3.3.0', 'org.gone': '2.5.0'}.get(g)

    CATALOG = (
        '[versions]\n'
        '# https://mvnrepository.com/artifact/io.ktor/ktor-server-core-jvm @*\n'
        'ktor = "3.5.1"\n'
        '# https://mvnrepository.com/artifact/org.cyclonedx.bom/org.cyclonedx.bom.gradle.plugin @*\n'
        'cdx_wrong = "2.0.0"\n'
        '# https://plugins.gradle.org/plugin/org.cyclonedx.bom @*\n'
        'cdx_right = "3.3.0"\n'
        '# https://mvnrepository.com/artifact/org.old/lib @*\n'
        'oldlib = "5.0.0"\n'
        '# https://mvnrepository.com/artifact/org.gone/org.gone.gradle.plugin @*\n'
        'gone = "1.0.0"\n'
        'jdk = "{{ jdk_version }}"\n'
    )

    def _audit(self):
        f = Path(tempfile.mkdtemp()) / 'libs.versions.toml'
        f.write_text(self.CATALOG, encoding='utf-8')
        self.addCleanup(shutil.rmtree, f.parent, ignore_errors=True)
        res = gradleInit.audit_version_sources(
            gradleInit.VersionManager(f), self._Maven(), self._Portal())
        return {r['name']: r for r in res}

    def test_verdicts(self):
        by = self._audit()
        self.assertEqual(by['ktor']['verdict'], 'OK')
        # KEY CASE: local version itself outdated, still detected via cross-check
        self.assertEqual(by['cdx_wrong']['verdict'], 'SWITCH')
        self.assertEqual(by['cdx_wrong']['suggested_url'],
                         'https://plugins.gradle.org/plugin/org.cyclonedx.bom')
        self.assertEqual(by['cdx_right']['verdict'], 'OK')
        self.assertIn('behind', by['cdx_right']['message'])
        self.assertEqual(by['oldlib']['verdict'], 'STALE')
        self.assertEqual(by['gone']['verdict'], 'SWITCH')
        self.assertNotIn('jdk', by)  # templated entries skipped

    def test_finding_count(self):
        by = self._audit()
        findings = [r for r in by.values() if r['verdict'] in ('SWITCH', 'STALE')]
        self.assertEqual(len(findings), 3)

    def _audit_no_portal(self):
        f = Path(tempfile.mkdtemp()) / 'libs.versions.toml'
        f.write_text(
            '[versions]\n'
            '# https://mvnrepository.com/artifact/org.gone/org.gone.gradle.plugin @*\n'
            'gone = "3.1.5"\n'
            '# https://plugins.gradle.org/plugin/org.cyclonedx.bom @*\n'
            'cdx = "3.3.0"\n', encoding='utf-8')
        self.addCleanup(shutil.rmtree, f.parent, ignore_errors=True)
        res = gradleInit.audit_version_sources(
            gradleInit.VersionManager(f), self._Maven(), None)
        return {r['name']: r for r in res}

    def test_missing_portal_resolver_is_not_reported_as_absent(self):
        by = self._audit_no_portal()
        # marker not on Central, portal unchecked: UNKNOWN naming the cause
        self.assertEqual(by['gone']['verdict'], 'UNKNOWN')
        self.assertIn('resolver not installed', by['gone']['message'])
        self.assertNotIn('not found on either', by['gone']['message'])

    def test_fix_rewrites_url_and_reaudit_is_clean(self):
        f = Path(tempfile.mkdtemp()) / 'libs.versions.toml'
        f.write_text(
            '[versions]\n'
            '# https://mvnrepository.com/artifact/org.beryx.jlink/org.beryx.jlink.gradle.plugin @*\n'
            'beryx_jlink = "3.1.5"\n', encoding='utf-8')
        self.addCleanup(shutil.rmtree, f.parent, ignore_errors=True)
        class Maven:
            def get_latest_version(self, g, a): return None
        class Portal:
            def get_latest_version(self, g, a): return '4.1.0'
        mgr = gradleInit.VersionManager(f)
        audit = gradleInit.audit_version_sources(mgr, Maven(), Portal())
        self.assertEqual(audit[0]['verdict'], 'SWITCH')
        self.assertTrue(mgr.update_source_url('beryx_jlink', audit[0]['suggested_url']))
        txt = f.read_text(encoding='utf-8')
        self.assertIn('# https://plugins.gradle.org/plugin/org.beryx.jlink @*', txt)
        self.assertIn('beryx_jlink = "3.1.5"', txt)  # version untouched, raised by --update
        self.assertNotIn('\r', txt)
        re_audit = gradleInit.audit_version_sources(
            gradleInit.VersionManager(f), Maven(), Portal())
        self.assertEqual(re_audit[0]['verdict'], 'OK')

    def test_missing_portal_resolver_never_recommends_stale_mirror(self):
        by = self._audit_no_portal()
        # portal-configured entry: Central mirror (1.4.0) must NOT become a
        # switch recommendation while the configured source is unchecked
        self.assertEqual(by['cdx']['verdict'], 'UNKNOWN')
        self.assertIsNone(by['cdx']['suggested_url'])
        self.assertIn('authority unverified', by['cdx']['message'])

class TestSelfUpdateGitInteractive(unittest.TestCase):
    """self_update_git must run 'git pull' with inherited stdio so ssh can
    prompt for a key passphrase; capture_output turned a passphrase-protected
    key into 'Permission denied (publickey)'."""

    def _run(self, pull_rc):
        calls = []
        class R:
            def __init__(self, rc, out=''):
                self.returncode = rc; self.stdout = out; self.stderr = ''
        def fake_run(cmd, **kw):
            calls.append((cmd, kw))
            if 'rev-parse' in cmd:
                return R(0, '/tmp/repo\n')
            return R(pull_rc)
        import io, contextlib
        orig = gradleInit.subprocess.run
        gradleInit.subprocess.run = fake_run
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = gradleInit.self_update_git(Path(gradleInit.__file__))
        finally:
            gradleInit.subprocess.run = orig
        return rc, calls, buf.getvalue()

    def test_pull_runs_with_inherited_stdio(self):
        rc, calls, _ = self._run(pull_rc=0)
        self.assertEqual(rc, 0)
        pull = [kw for cmd, kw in calls if 'pull' in cmd][0]
        self.assertNotIn('capture_output', pull)
        self.assertNotIn('stdout', pull)

    def test_failure_prints_ssh_hint(self):
        rc, _, out = self._run(pull_rc=1)
        self.assertEqual(rc, 1)
        self.assertIn('ssh-add', out)
        self.assertIn('Permission denied (publickey)', out)



class TestTemplateRepositoryPolicy(unittest.TestCase):
    """Dependency repositories are declared once, in settings.gradle.kts, with
    FAIL_ON_PROJECT_REPOS. A repositories {} block in a build file would take
    precedence silently (PREFER_PROJECT is Gradle's default) and bypass an
    internal mirror configured via repository_url."""

    STANDALONE = ['java-library', 'java-single', 'kotlin-library', 'kotlin-single', 'kotlin-javaFX', 'ktor', 'springboot']
    ROOTS = ['multiproject-root', 'kotlin-multi']

    @classmethod
    def setUpClass(cls):
        sibling = Path(gradleinit_path).resolve().parent.parent / 'gradleInitTemplates'
        if not (sibling / 'java-single' / 'TEMPLATE.md').exists():
            raise unittest.SkipTest('local gradleInitTemplates checkout not found')
        cls.templates = sibling

    def test_standalone_templates_declare_repositories_in_settings_only(self):
        import re
        for name in self.STANDALONE:
            with self.subTest(template=name):
                build = (self.templates / name / 'build.gradle.kts').read_text(encoding='utf-8')
                settings = (self.templates / name / 'settings.gradle.kts').read_text(encoding='utf-8')
                self.assertIsNone(re.search(r'^repositories\s*\{', build, re.M),
                                  f'{name}: repositories block in build.gradle.kts')
                self.assertIn('RepositoriesMode.FAIL_ON_PROJECT_REPOS', settings)
                self.assertIn('dependencyResolutionManagement', settings)

    def test_root_templates_ship_a_root_build_file(self):
        for name in self.ROOTS:
            with self.subTest(template=name):
                self.assertTrue((self.templates / name / 'build.gradle.kts').is_file())
                props = (self.templates / name / 'gradle.properties').read_text(encoding='utf-8')
                self.assertNotIn('jdkVersion', props, f'{name}: dead jdkVersion property')

    def test_fromenv_example_follows_project_jdk(self):
        for name in self.STANDALONE + self.ROOTS:
            with self.subTest(template=name):
                props = (self.templates / name / 'gradle.properties').read_text(encoding='utf-8')
                self.assertIn('fromEnv=JAVA_HOME_{{ jdk_version }}_X64', props)
                self.assertNotIn('JAVA_HOME_8_X64', props)

    def test_every_template_ships_the_roundtrip_scripts(self):
        for name in self.STANDALONE + self.ROOTS:
            with self.subTest(template=name):
                self.assertTrue((self.templates / name / 'dump_src.sh.raw').is_file())
                self.assertTrue((self.templates / name / 'extract.sh.raw').is_file())
                text = (self.templates / name / 'extract.sh.raw').read_text(encoding='utf-8')
                self.assertIn('DEVL_ROOT', text)
                self.assertIn('EXTRACT_DOWNLOAD_DIR', text)

    def test_no_template_links_to_the_wrong_github_org(self):
        for readme in self.templates.glob('*/README.md'):
            with self.subTest(readme=readme.parent.name):
                self.assertNotIn('github.com/anthropics/gradleInit',
                                 readme.read_text(encoding='utf-8'))


class TestJavaSingleTemplate(unittest.TestCase):
    """java-single: pure Java application with a main class, installDist as the
    default delivery and Shadow as opt-in; usable standalone and as subproject."""

    @classmethod
    def setUpClass(cls):
        sibling = Path(gradleinit_path).resolve().parent.parent / 'gradleInitTemplates'
        if not (sibling / 'java-single' / 'TEMPLATE.md').exists():
            raise unittest.SkipTest('local gradleInitTemplates checkout not found')
        cls.templates = sibling
        cls.workdir = Path(tempfile.mkdtemp(prefix='gradleInit_javasingle_'))
        cls.env = os.environ.copy()
        home = cls.workdir / 'home'
        home.mkdir()
        cls.env['HOME'] = str(home)
        cls.env['USERPROFILE'] = str(home)
        # HOME is redirected, so git has no identity: provide one for the initial commit
        for _k in ('GIT_AUTHOR_NAME', 'GIT_COMMITTER_NAME'):
            cls.env.setdefault(_k, 'gradleInit test')
        for _k in ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL'):
            cls.env.setdefault(_k, 'test@example.com')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def _init(self, name, *extra):
        cmd = [sys.executable, gradleinit_path, 'init', name,
               '--template', str(self.templates / 'java-single'),
               '--group', 'ch.example.app', '--no-interactive', *extra]
        result = subprocess.run(cmd, cwd=self.workdir, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return self.workdir / name

    def test_default_is_application_with_installdist_and_no_shadow(self):
        project = self._init('app_default')
        build = (project / 'build.gradle.kts').read_text(encoding='utf-8')
        self.assertIn('    application\n', build)
        self.assertIn('mainClass.set("ch.example.app.Main")', build)
        self.assertIn('"Main-Class" to application.mainClass.get()', build)
        self.assertIn('Component.Type.APPLICATION', build)
        self.assertNotIn('shadow', build)
        catalog = (project / 'gradle' / 'libs.versions.toml').read_text(encoding='utf-8')
        self.assertNotIn('shadow', catalog)
        main = project / 'src' / 'main' / 'java' / 'ch' / 'example' / 'app' / 'Main.java'
        self.assertTrue(main.is_file())
        self.assertIn('public static void main(String[] args)', main.read_text(encoding='utf-8'))
        self.assertTrue((project / 'src' / 'test' / 'java' / 'ch' / 'example' / 'app' / 'MainTest.java').is_file())
        self.assertIn('FAIL_ON_PROJECT_REPOS', (project / 'settings.gradle.kts').read_text(encoding='utf-8'))
        self.assertIn('*.tar.bz2', (project / '.gitignore').read_text(encoding='utf-8'))
        # round-trip scripts: copied from .raw, executable in the git index
        self.assertTrue((project / 'extract.sh').is_file())
        if gradleInit.GIT_AVAILABLE and (project / '.git').is_dir():
            modes = subprocess.run(['git', 'ls-files', '-s', 'extract.sh', 'dump_src.sh'],
                                   cwd=project, capture_output=True, text=True).stdout
            self.assertEqual(modes.count('100755 '), 2, modes)

    def test_shadow_opt_in_adds_plugin_catalog_and_task(self):
        project = self._init('app_shadow', '--config', 'enable_shadow=true')
        build = (project / 'build.gradle.kts').read_text(encoding='utf-8')
        self.assertIn('alias(libs.plugins.shadow)', build)
        self.assertIn('tasks.shadowJar', build)
        self.assertIn('mergeServiceFiles()', build)
        catalog = (project / 'gradle' / 'libs.versions.toml').read_text(encoding='utf-8')
        self.assertIn('shadow = { id = "com.gradleup.shadow"', catalog)
        self.assertIn('## Fat jar (Shadow)', (project / 'README.md').read_text(encoding='utf-8'))

    def test_subproject_inherits_root_group(self):
        cmd = [sys.executable, gradleinit_path, 'init', 'mp',
               '--template', str(self.templates / 'multiproject-root'),
               '--group', 'ch.example.mp', '--no-interactive']
        result = subprocess.run(cmd, cwd=self.workdir, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        root = self.workdir / 'mp'
        self.assertTrue((root / 'build.gradle.kts').is_file(), 'root build file missing')
        cmd = [sys.executable, gradleinit_path, 'subproject', 'svc',
               '--template', str(self.templates / 'java-single')]
        result = subprocess.run(cmd, cwd=root, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Group from root project: ch.example.mp', result.stdout)
        self.assertIn('Package: ch.example.mp.svc', result.stdout)
        # package = root group + module suffix, sources in the package directory
        main = root / 'svc' / 'src' / 'main' / 'java' / 'ch' / 'example' / 'mp' / 'svc' / 'Main.java'
        self.assertTrue(main.is_file(), 'subproject sources must use the root group plus module suffix')
        self.assertIn('package ch.example.mp.svc;', main.read_text(encoding='utf-8'))
        build = (root / 'svc' / 'build.gradle.kts').read_text(encoding='utf-8')
        self.assertIn('id("java-common-conventions")', build)
        self.assertIn('mainClass.set("ch.example.mp.svc.Main")', build)
        catalog = (root / 'gradle' / 'libs.versions.toml').read_text(encoding='utf-8')
        self.assertIn('junit-platform-launcher', catalog)

    def test_two_ktor_subprojects_get_distinct_packages_and_ports(self):
        if not (self.templates / 'ktor' / 'TEMPLATE.md').exists():
            self.skipTest('ktor template not found')
        cmd = [sys.executable, gradleinit_path, 'init', 'mp2',
               '--template', str(self.templates / 'multiproject-root'),
               '--group', 'ch.example.swix', '--no-interactive']
        result = subprocess.run(cmd, cwd=self.workdir, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        root = self.workdir / 'mp2'
        for name in ('fileact-connector', 'fileact-simulator'):
            cmd = [sys.executable, gradleinit_path, 'subproject', name,
                   '--template', str(self.templates / 'ktor')]
            result = subprocess.run(cmd, cwd=root, env=self.env,
                                    capture_output=True, text=True, timeout=300)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        base = ('src', 'main', 'kotlin', 'ch', 'example', 'swix', 'fileact')
        app_c = root / 'fileact-connector' / Path(*base) / 'connector' / 'Application.kt'
        app_s = root / 'fileact-simulator' / Path(*base) / 'simulator' / 'Application.kt'
        self.assertTrue(app_c.is_file(), 'connector sources in package directory')
        self.assertTrue(app_s.is_file(), 'simulator sources in package directory')
        self.assertIn('package ch.example.swix.fileact.connector', app_c.read_text(encoding='utf-8'))
        self.assertIn('package ch.example.swix.fileact.simulator', app_s.read_text(encoding='utf-8'))
        yaml_c = (root / 'fileact-connector' / 'src' / 'main' / 'resources' / 'application.yaml').read_text(encoding='utf-8')
        yaml_s = (root / 'fileact-simulator' / 'src' / 'main' / 'resources' / 'application.yaml').read_text(encoding='utf-8')
        self.assertIn('ch.example.swix.fileact.connector.ApplicationKt.module', yaml_c)
        self.assertIn('ch.example.swix.fileact.simulator.ApplicationKt.module', yaml_s)
        # second service on the next free port, not 8080 twice
        self.assertIn('port: 8080', yaml_c)
        self.assertIn('port: 8081', yaml_s)


class TestKotlinLibraryTemplate(unittest.TestCase):
    """kotlin-library: Kotlin library without main class; maven-publish and
    sources jar standalone, plain conventions module as subproject."""

    @classmethod
    def setUpClass(cls):
        sibling = Path(gradleinit_path).resolve().parent.parent / 'gradleInitTemplates'
        if not (sibling / 'kotlin-library' / 'TEMPLATE.md').exists():
            raise unittest.SkipTest('local gradleInitTemplates checkout not found')
        cls.templates = sibling
        cls.workdir = Path(tempfile.mkdtemp(prefix='gradleInit_kotlinlib_'))
        cls.env = os.environ.copy()
        home = cls.workdir / 'home'
        home.mkdir()
        cls.env['HOME'] = str(home)
        cls.env['USERPROFILE'] = str(home)
        # HOME is redirected, so git has no identity: provide one for the initial commit
        for _k in ('GIT_AUTHOR_NAME', 'GIT_COMMITTER_NAME'):
            cls.env.setdefault(_k, 'gradleInit test')
        for _k in ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL'):
            cls.env.setdefault(_k, 'test@example.com')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.workdir, ignore_errors=True)

    def _init(self, name, *extra):
        cmd = [sys.executable, gradleinit_path, 'init', name,
               '--template', str(self.templates / 'kotlin-library'),
               '--group', 'ch.example.lib', '--no-interactive', *extra]
        result = subprocess.run(cmd, cwd=self.workdir, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return self.workdir / name

    def test_default_is_publishable_library_without_main(self):
        project = self._init('lib_default', '--config',
                             'publish_repository_url=https://maven.pkg.github.com/acme/lib')
        build = (project / 'build.gradle.kts').read_text(encoding='utf-8')
        self.assertIn('alias(libs.plugins.kotlin.jvm)', build)
        self.assertIn('`java-library`', build)
        self.assertIn('`maven-publish`', build)
        self.assertIn('withSourcesJar()', build)
        self.assertIn('create<MavenPublication>("maven")', build)
        self.assertIn('.orElse("https://maven.pkg.github.com/acme/lib")', build)
        self.assertIn('Component.Type.LIBRARY', build)
        self.assertNotIn('application', build.replace('applicationName', ''))
        self.assertNotIn('mainClass', build)
        self.assertNotIn('shadow', build)
        src = project / 'src' / 'main' / 'kotlin' / 'ch' / 'example' / 'lib' / 'Greeter.kt'
        self.assertTrue(src.is_file())
        self.assertIn('package ch.example.lib', src.read_text(encoding='utf-8'))
        self.assertTrue((project / 'src' / 'test' / 'kotlin' / 'ch' / 'example' / 'lib' / 'GreeterTest.kt').is_file())
        catalog = (project / 'gradle' / 'libs.versions.toml').read_text(encoding='utf-8')
        self.assertIn('kotlin-jvm = { id = "org.jetbrains.kotlin.jvm"', catalog)
        self.assertIn('mockk', catalog)
        readme = (project / 'README.md').read_text(encoding='utf-8')
        self.assertIn('includeBuild("../lib_default")', readme)
        self.assertIn('ch.example.lib:lib_default', readme)
        self.assertIn('FAIL_ON_PROJECT_REPOS', (project / 'settings.gradle.kts').read_text(encoding='utf-8'))
        # README badge links to LICENSE, so LICENSE exists (config default MIT)
        self.assertTrue((project / 'LICENSE').is_file())
        self.assertIn('MIT License', (project / 'LICENSE').read_text(encoding='utf-8'))

    def test_publish_opt_out(self):
        project = self._init('lib_nopub', '--config', 'enable_publish=false')
        build = (project / 'build.gradle.kts').read_text(encoding='utf-8')
        self.assertNotIn('maven-publish', build)
        self.assertNotIn('publishing {', build)
        self.assertNotIn('## Publish', (project / 'README.md').read_text(encoding='utf-8'))

    def test_subproject_uses_kotlin_conventions(self):
        cmd = [sys.executable, gradleinit_path, 'init', 'mp',
               '--template', str(self.templates / 'multiproject-root'),
               '--group', 'ch.example.mp', '--no-interactive']
        result = subprocess.run(cmd, cwd=self.workdir, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        root = self.workdir / 'mp'
        cmd = [sys.executable, gradleinit_path, 'subproject', 'shared-model',
               '--template', str(self.templates / 'kotlin-library')]
        result = subprocess.run(cmd, cwd=root, env=self.env,
                                capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        build = (root / 'shared-model' / 'build.gradle.kts').read_text(encoding='utf-8')
        self.assertIn('id("kotlin-common-conventions")', build)
        self.assertIn('`java-library`', build)
        self.assertNotIn('maven-publish', build)
        src = root / 'shared-model' / 'src' / 'main' / 'kotlin' / 'ch' / 'example' / 'mp' / 'shared' / 'model' / 'Greeter.kt'
        self.assertTrue(src.is_file(), 'subproject sources in root group + module suffix package')
        self.assertIn('package ch.example.mp.shared.model', src.read_text(encoding='utf-8'))
        self.assertIn('include("shared-model")', (root / 'settings.gradle.kts').read_text(encoding='utf-8'))
        readme = (root / 'README.md').read_text(encoding='utf-8')
        self.assertIn('  shared-model/', readme, 'root README structure block lists the module')
        self.assertIn('Kotlin Library (subproject)', readme)
        catalog = (root / 'gradle' / 'libs.versions.toml').read_text(encoding='utf-8')
        self.assertIn('mockk', catalog)
        self.assertTrue(catalog.endswith('\n'), 'merged catalog must end with a newline')


class TestReadmeBadgeSync(unittest.TestCase):
    """sync_readme_badges rewrites the version badges from the project's own
    catalog and wrapper, so README and catalog never disagree after
    'versions --update'."""

    def _project(self):
        root = Path(tempfile.mkdtemp(prefix='badges_'))
        (root / 'gradle' / 'wrapper').mkdir(parents=True)
        (root / 'gradle' / 'libs.versions.toml').write_text(
            '[versions]\njdk = "25"\nkotlin = "2.5.0"\nktor = "3.6.2"\n\n'
            '[libraries]\nx = { module = "a:b", version.ref = "ktor" }\n', encoding='utf-8')
        (root / 'gradle' / 'wrapper' / 'gradle-wrapper.properties').write_text(
            'distributionUrl=https\\://services.gradle.org/distributions/gradle-9.9.3-bin.zip\n',
            encoding='utf-8')
        (root / 'README.md').write_text(
            '[![Kotlin](https://img.shields.io/badge/Kotlin-2.4.20-7F52FF.svg?logo=kotlin)](https://kotlinlang.org)\n'
            '[![Ktor](https://img.shields.io/badge/Ktor--087CFA.svg?logo=ktor)](https://ktor.io)\n'
            '[![Gradle](https://img.shields.io/badge/Gradle-9.x-02303A.svg?logo=gradle)](https://gradle.org)\n'
            '[![JDK](https://img.shields.io/badge/JDK-25-ED8B00.svg?logo=openjdk)](https://openjdk.org)\n'
            '[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)\n', encoding='utf-8')
        return root

    def test_badges_follow_catalog_and_wrapper(self):
        root = self._project()
        try:
            changes = gradleInit.sync_readme_badges(root)
            self.assertEqual(len(changes), 3, changes)
            text = (root / 'README.md').read_text(encoding='utf-8')
            self.assertIn('badge/Kotlin-2.5.0-7F52FF', text)
            self.assertIn('badge/Ktor-3.6.2-087CFA', text)
            self.assertIn('badge/Gradle-9.9.3-02303A', text)
            self.assertIn('badge/JDK-25-ED8B00', text)
            self.assertIn('badge/License-MIT-blue', text)
            self.assertEqual(gradleInit.sync_readme_badges(root), [], 'second run is a no-op')
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_without_readme_nothing_happens(self):
        root = Path(tempfile.mkdtemp(prefix='badges_'))
        try:
            self.assertEqual(gradleInit.sync_readme_badges(root), [])
        finally:
            shutil.rmtree(root, ignore_errors=True)


class TestWriteLicenseFile(unittest.TestCase):
    """write_license_file: MIT full text, placeholder for Apache/GPL, nothing
    for Proprietary or an unset license."""

    def test_mit_apache_proprietary(self):
        root = Path(tempfile.mkdtemp(prefix='license_'))
        try:
            ctx = {'license': 'MIT', 'company': 'Acme AG', 'year': 2026}
            self.assertIsNotNone(gradleInit.write_license_file(root, ctx))
            text = (root / 'LICENSE').read_text(encoding='utf-8')
            self.assertIn('MIT License', text)
            self.assertIn('Copyright (c) 2026 Acme AG', text)
            (root / 'LICENSE').unlink()
            ctx = {'license': 'Apache-2.0', 'author': 'Urs', 'year': 2026}
            gradleInit.write_license_file(root, ctx)
            text = (root / 'LICENSE').read_text(encoding='utf-8')
            self.assertIn('SPDX-License-Identifier: Apache-2.0', text)
            self.assertIn('apache.org/licenses/LICENSE-2.0', text)
            (root / 'LICENSE').unlink()
            self.assertIsNone(gradleInit.write_license_file(root, {'license': 'Proprietary'}))
            self.assertIsNone(gradleInit.write_license_file(root, {}))
            self.assertFalse((root / 'LICENSE').exists())
        finally:
            shutil.rmtree(root, ignore_errors=True)


class TestNextFreeServerPort(unittest.TestCase):
    """next_free_server_port: default 8080 in an empty root, otherwise one
    above the highest port the existing modules listen on."""

    def test_default_without_services(self):
        root = Path(tempfile.mkdtemp(prefix='ports_'))
        try:
            self.assertEqual(gradleInit.next_free_server_port(root), 8080)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_reads_ktor_yaml_and_spring_properties(self):
        root = Path(tempfile.mkdtemp(prefix='ports_'))
        try:
            a = root / 'a' / 'src' / 'main' / 'resources'
            a.mkdir(parents=True)
            (a / 'application.yaml').write_text('ktor:\n  deployment:\n    port: 8080\n', encoding='utf-8')
            b = root / 'b' / 'src' / 'main' / 'resources'
            b.mkdir(parents=True)
            (b / 'application.properties').write_text('server.port=8085\n', encoding='utf-8')
            self.assertEqual(gradleInit.used_server_ports(root), [8080, 8085])
            self.assertEqual(gradleInit.next_free_server_port(root), 8086)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class TestPackageDerivation(unittest.TestCase):
    """module_package_suffix / apply_package_context: subproject packages are
    the root group plus a suffix from the module name."""

    def test_module_package_suffix(self):
        cases = {
            'fileact-connector': 'fileact.connector',
            'My_Mod2': 'my.mod2',
            '3d-view': '_3d.view',
            'fun': 'fun_',
            'svc': 'svc',
        }
        for name, expected in cases.items():
            self.assertEqual(gradleInit.module_package_suffix(name), expected, name)

    def test_init_package_is_group(self):
        ctx = {'group': 'ch.acme.app'}
        gradleInit.apply_package_context(ctx)
        self.assertEqual(ctx['package'], 'ch.acme.app')
        self.assertEqual(ctx['package_path'], 'ch/acme/app')
        self.assertEqual(ctx['group_path'], 'ch/acme/app')

    def test_subproject_package_adds_module_suffix(self):
        ctx = {'group': 'ch.acme.app'}
        gradleInit.apply_package_context(ctx, 'fileact-core')
        self.assertEqual(ctx['package'], 'ch.acme.app.fileact.core')
        self.assertEqual(ctx['package_path'], 'ch/acme/app/fileact/core')

    def test_explicit_package_is_kept(self):
        ctx = {'group': 'ch.acme.app', 'package': 'ch.acme.custom'}
        gradleInit.apply_package_context(ctx, 'whatever')
        self.assertEqual(ctx['package'], 'ch.acme.custom')
        self.assertEqual(ctx['package_path'], 'ch/acme/custom')


class TestDetectRootGroup(unittest.TestCase):
    """detect_root_group reads group = "..." from the buildSrc conventions."""

    def test_reads_group_from_java_common_conventions(self):
        root = Path(tempfile.mkdtemp(prefix='rootgroup_'))
        try:
            conv = root / 'buildSrc' / 'src' / 'main' / 'kotlin'
            conv.mkdir(parents=True)
            (conv / 'java-common-conventions.gradle.kts').write_text(
                'plugins { java }\n\ngroup = "ch.acme.tools"\nversion = "1.0"\n', encoding='utf-8')
            self.assertEqual(gradleInit.detect_root_group(root), 'ch.acme.tools')
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_returns_none_without_literal_group(self):
        root = Path(tempfile.mkdtemp(prefix='rootgroup_'))
        try:
            (root / 'build.gradle.kts').write_text('// nothing here\n', encoding='utf-8')
            self.assertIsNone(gradleInit.detect_root_group(root))
        finally:
            shutil.rmtree(root, ignore_errors=True)


class TestGradlewExecutableBitInIndex(unittest.TestCase):
    """The initial commit must carry gradlew as 100755. os.chmod is ineffective
    on Windows (core.fileMode=false), so the mode is set in the index with
    git update-index --chmod=+x."""

    def test_initial_commit_has_gradlew_mode_100755(self):
        if not gradleInit.GIT_AVAILABLE:
            self.skipTest('git not available')
        target = Path(tempfile.mkdtemp(prefix='gradlew_mode_'))
        try:
            (target / 'gradlew').write_bytes(b'#!/bin/sh\necho wrapper\n')
            (target / 'settings.gradle.kts').write_bytes(b'rootProject.name = "x"\n')
            gen = gradleInit.ProjectGenerator.__new__(gradleInit.ProjectGenerator)
            gen.target_path = target
            env_backup = {k: os.environ.get(k) for k in ('GIT_AUTHOR_NAME', 'GIT_AUTHOR_EMAIL',
                                                          'GIT_COMMITTER_NAME', 'GIT_COMMITTER_EMAIL')}
            os.environ.update({'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.org',
                               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.org'})
            try:
                import io, contextlib
                with contextlib.redirect_stdout(io.StringIO()):
                    gen._initialize_git_repository()
            finally:
                for k, v in env_backup.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            result = subprocess.run(['git', 'ls-files', '-s', 'gradlew'], cwd=target,
                                    capture_output=True, text=True)
            self.assertTrue(result.stdout.startswith('100755 '), result.stdout)
            log = subprocess.run(['git', 'log', '--oneline'], cwd=target,
                                 capture_output=True, text=True)
            self.assertIn('Initial commit from gradleInit', log.stdout)
        finally:
            shutil.rmtree(target, ignore_errors=True)


# ============================================================================
# Test Runner
# ============================================================================

def run_tests(verbosity=2):
    """Run every TestCase in this module.

    Until v0078 this built a hand-picked suite of five classes, so the classes
    added since (repository policy, java-single, root group, index modes,
    package derivation, ...) only ran under 'python -m unittest' and in CI,
    never through run_all_tests.sh. Loading the module makes the local run
    and the CI run the same set.
    """
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])

    # Run tests
    runner = unittest.TextTestRunner(verbosity=verbosity)
    result = runner.run(suite)

    # Return success
    return result.wasSuccessful()


if __name__ == '__main__':
    print("=" * 70)
    print("  gradleInit.py - Comprehensive Test Suite")
    print("=" * 70)
    print()
    print("Running tests...")
    print()

    success = run_tests()

    print()
    print("=" * 70)
    if success:
        print("  [OK] All tests passed!")
    else:
        print("  [ERROR] Some tests failed")
    print("=" * 70)

    sys.exit(0 if success else 1)