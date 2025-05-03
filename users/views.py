# Create your views here.

from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.contrib.auth.forms import AuthenticationForm

def login_view(request):
    """
    Представление для входа в систему
    """
    if request.method == 'POST':
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            username = form.cleaned_data.get('username')
            password = form.cleaned_data.get('password')
            user = authenticate(username=username, password=password)
            if user is not None:
                login(request, user)
                messages.info(request, f"Вы вошли в систему как {username}")
                return redirect('home')
            else:
                messages.error(request, "Неверный email или пароль")
        else:
            messages.error(request, "Неверный email или пароль")
    else:
        form = AuthenticationForm()
    
    return render(request, 'login.html', {'form': form})

def logout_view(request):
    """
    Представление для выхода из системы
    """
    logout(request)
    messages.success(request, 'Вы успешно вышли из системы')
    return redirect('home')
