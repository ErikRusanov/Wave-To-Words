from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User
from .utils import send_user_created_email


class UserAdmin(BaseUserAdmin):
    list_display = (
        "email",
        "name",
        "minutes_left",
        "is_staff",
        "is_superuser",
        "created_at",
        "updated_at",
    )
    list_filter = ("is_staff", "is_superuser", "is_active")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal Info", {"fields": ("name", "minutes_left")}),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "name", "minutes_left", "password1", "password2"),
            },
        ),
    )
    search_fields = ("email", "name")
    ordering = ("email",)
    readonly_fields = ("created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        """
        Переопределяем метод сохранения для отправки email при создании пользователя
        """
        # Проверяем, создается ли новый пользователь
        is_new_user = not change

        # Сохраняем пароль в открытом виде для отправки в email (только при создании)
        raw_password = None
        if is_new_user and hasattr(form, "cleaned_data"):
            raw_password = form.cleaned_data.get("password1")

        # Сохраняем пользователя
        super().save_model(request, obj, form, change)

        # Отправляем email только при создании нового пользователя
        if is_new_user and raw_password:
            try:
                email_sent = send_user_created_email(obj, raw_password)
                if email_sent:
                    messages.success(
                        request,
                        f"Пользователь {obj.email} создан. Email с данными для входа отправлен на адрес {obj.email}.",
                    )
                else:
                    messages.warning(
                        request,
                        f"Пользователь {obj.email} создан, но не удалось отправить email. "
                        f"Проверьте настройки SMTP или отправьте данные вручную.",
                    )
            except Exception as e:
                messages.error(
                    request,
                    f"Пользователь {obj.email} создан, но произошла ошибка при отправке email: {str(e)}",
                )


admin.site.register(User, UserAdmin)
