import os
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Fix Django templates formatting to prevent Prettier issues"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only show what would be changed without making changes",
        )

    def handle(self, *args, **options):
        dry_run = options.get("dry_run", False)
        
        # Define the templates directory
        base_dir = settings.BASE_DIR
        templates_dir = base_dir / "templates"
        
        if not templates_dir.exists():
            self.stderr.write(
                self.style.ERROR(f"Templates directory not found at {templates_dir}")
            )
            return
        
        # Find all HTML files
        html_files = list(templates_dir.glob("**/*.html"))
        self.stdout.write(f"Found {len(html_files)} template files")
        
        fixed_count = 0
        
        for html_file in html_files:
            fixed, content = self._fix_template(html_file)
            
            if fixed:
                fixed_count += 1
                rel_path = html_file.relative_to(base_dir)
                
                if dry_run:
                    self.stdout.write(f"Would fix: {rel_path}")
                else:
                    self.stdout.write(f"Fixing: {rel_path}")
                    html_file.write_text(content, encoding="utf-8")
        
        if dry_run:
            self.stdout.write(
                self.style.SUCCESS(f"Would fix {fixed_count} template files")
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(f"Fixed {fixed_count} template files")
            )
    
    def _fix_template(self, file_path):
        """Fix Django template formatting."""
        content = file_path.read_text(encoding="utf-8")
        original_content = content
        
        # Fix pattern 1: {% extends "base.html" %} {% block title %}
        pattern1 = r'({% extends [^%]+ %}) +({% block)'
        content = re.sub(pattern1, r'\1\n\n\2', content)
        
        # Fix pattern 2: {% endblock %} {% block content %}
        pattern2 = r'({% endblock %}) +({% block)'
        content = re.sub(pattern2, r'\1\n\n\2', content)
        
        # Fix pattern 3: consecutive blocks without newlines
        pattern3 = r'({% block [^%]+ %}\n)([^\n])'
        content = re.sub(pattern3, r'\1\n\2', content)
        
        # Fix pattern 4: before endblock
        pattern4 = r'([^\n])\n({% endblock %})'
        content = re.sub(pattern4, r'\1\n\n\2', content)
        
        # Fix pattern 5: Broken block tags with newlines
        pattern5 = r'({% block\s*)\n(\s*\w+ %})'
        content = re.sub(pattern5, r'\1\2', content)
        
        # Fix pattern 6: Extra spaces in block tags
        pattern6 = r'({%\s+)(.*?)(\s+%})'
        content = re.sub(pattern6, r'{% \2 %}', content)
        
        # Check if anything was changed
        return content != original_content, content 