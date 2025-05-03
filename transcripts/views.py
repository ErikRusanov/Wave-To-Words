from django.shortcuts import render, redirect
import os
import uuid
import json
import subprocess
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.contrib import messages

from .models import Transcript

# Create your views here.

def home(request):
    """
    Домашняя страница сервиса
    """
    return render(request, 'index.html')

@login_required
def upload_file(request):
    """
    Страница для загрузки аудио/видео файлов.
    """
    return render(request, 'upload.html')
