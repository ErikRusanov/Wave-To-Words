document.addEventListener("DOMContentLoaded", function () {
  const form = document.getElementById("uploadForm");
  if (!form) return; // Выходим, если формы нет на странице
  
  const progressBar = document.querySelector(".progress");
  const progressValue = document.querySelector(".progress-bar");
  const s3ProgressContainer = document.querySelector(".s3-progress-container");
  const s3ProgressBar = document.querySelector(".s3-progress-bar");
  const s3ProgressValue = document.querySelector(".s3-progress-value");
  const uploadStatus = document.querySelector(".upload-status");
  const uploadStatusText = document.getElementById("uploadStatusText");
  const transcriptDetails = document.getElementById("transcriptDetails");
  const errorMessage = document.getElementById("errorMessage");
  const submitButton = form.querySelector('button[type="submit"]');

  // Скрываем все элементы прогресса при загрузке страницы
  progressBar.style.display = "none";
  s3ProgressContainer.style.display = "none";
  uploadStatus.style.display = "none";

  let eventSource = null;
  let hasSSEFailed = false; // Флаг для отслеживания неудачного подключения SSE

  // Получаем CSRF токен из cookie
  function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== "") {
      const cookies = document.cookie.split(";");
      for (let i = 0; i < cookies.length; i++) {
        const cookie = cookies[i].trim();
        if (cookie.substring(0, name.length + 1) === name + "=") {
          cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
          break;
        }
      }
    }
    return cookieValue;
  }
  const csrftoken = getCookie("csrftoken");

  // Функция для подключения к SSE и получения обновлений о прогрессе
  function connectToEventSource(uploadId) {
    if (eventSource) {
      eventSource.close();
    }

    const url = `/transcripts/upload-progress/${uploadId}/`;
    eventSource = new EventSource(url);
    console.log(`Подключение к SSE: ${url}`);

    eventSource.onmessage = function (event) {
      const data = JSON.parse(event.data);
      console.log("Получены данные SSE:", data);

      // Обновляем основной прогресс-бар
      updateProgress(data.progress);

      // Обновляем прогресс S3 загрузки
      updateS3Progress(data.s3_progress);

      // Обновляем статусное сообщение
      uploadStatusText.textContent = data.message;

      // Если загрузка завершена
      if (data.status === "completed") {
        console.log("Загрузка завершена!");
        // Закрываем соединение с SSE
        eventSource.close();
        eventSource = null;

        // Скрываем индикатор загрузки
        uploadStatus.style.display = "none";

        // Оставляем полоску S3 видимой на 3 секунды с 100%, затем скрываем
        setTimeout(function () {
          s3ProgressContainer.style.display = "none";
        }, 3000);
      }

      // Если произошла ошибка
      if (data.status === "error") {
        console.error("Ошибка загрузки:", data.message);
        showError(data.message);
        // Закрываем соединение с SSE
        eventSource.close();
        eventSource = null;
      }
    };

    eventSource.onopen = function () {
      console.log("SSE соединение успешно установлено");
      hasSSEFailed = false;
    };

    eventSource.onerror = function (e) {
      console.error("SSE connection error", e);
      hasSSEFailed = true;

      // Закрываем соединение при ошибке
      eventSource.close();
      eventSource = null;

      // Вместо полного отказа, просто отображаем статическую информацию
      // и оставляем загрузку файла продолжаться
      uploadStatusText.textContent = "Загрузка файла продолжается...";
    };

    return eventSource;
  }

  // Функция для создания уникального ID загрузки
  function generateUploadId() {
    return "upload_" + Math.random().toString(36).substr(2, 9) + "_" + Date.now();
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();

    // Скрываем сообщения об ошибках при новой попытке
    errorMessage.style.display = "none";

    const formData = new FormData(form);
    const fileInput = document.getElementById("file");

    if (!fileInput.files.length) {
      showError("Пожалуйста, выберите файл для загрузки.");
      return;
    }

    // Проверка на допустимый размер файла (если нужны ограничения)
    if (fileInput.files[0].size > 2 * 1024 * 1024 * 1024) {
      // 2GB
      showError("Файл слишком большой. Максимальный размер 2GB.");
      return;
    }

    // Скрываем данные предыдущей загрузки если они есть
    transcriptDetails.style.display = "none";

    // Деактивируем кнопку отправки
    submitButton.disabled = true;

    // Показываем прогресс-бар и статус
    progressBar.style.display = "flex";
    uploadStatus.style.display = "flex";
    uploadStatusText.textContent = "Загрузка файла на сервер...";

    // Создаем уникальный ID загрузки на клиенте
    const clientUploadId = generateUploadId();
    formData.append("client_upload_id", clientUploadId);

    // Создаем два потока - один для отправки файла, один для отслеживания прогресса
    const xhr = new XMLHttpRequest();

    // Настраиваем обработчики для отслеживания загрузки на сервер
    xhr.upload.addEventListener("progress", function (e) {
      if (e.lengthComputable) {
        // Файл загружается на сервер, показываем до 80%
        const clientProgress = Math.round((e.loaded / e.total) * 80);
        updateProgress(clientProgress);

        if (clientProgress >= 80) {
          // Файл загружен на сервер, ожидаем загрузки в S3
          uploadStatusText.textContent = "Файл получен, подготовка для S3...";
          s3ProgressContainer.style.display = "flex";
        }
      }
    });

    xhr.addEventListener("load", function () {
      if (xhr.status === 200) {
        const response = JSON.parse(xhr.responseText);

        // Подключаемся к SSE для получения обновлений о прогрессе
        if (response.upload_id) {
          console.log(`Получен ID загрузки от сервера: ${response.upload_id}`);

          // Если SSE ранее не подключился или соединение прервалось
          if (!eventSource || eventSource.readyState === 2) {
            connectToEventSource(response.upload_id);
          }
        } else {
          console.error("Сервер не вернул upload_id");
        }

        // Заполняем информацию о файле
        document.getElementById("fileName").textContent = response.name;
        document.getElementById("fileSize").textContent = formatBytes(response.file_size_bytes);
        document.getElementById("duration").textContent = formatTime(
          response.audio_duration_seconds
        );
        document.getElementById("status").textContent = capitalizeFirstLetter(response.status);

        // Показываем блок с деталями
        transcriptDetails.style.display = "block";

        // Сбрасываем форму и разблокируем кнопку
        form.reset();
        submitButton.disabled = false;
      } else {
        // Ошибка
        let errorText = "Произошла ошибка при загрузке файла.";
        try {
          const response = JSON.parse(xhr.responseText);
          if (response.error) {
            errorText = response.error;
          }

          // Подключаемся к SSE для получения обновлений об ошибке (если есть upload_id)
          if (response.upload_id && !eventSource) {
            connectToEventSource(response.upload_id);
          }
        } catch (e) {
          console.error("Ошибка при разборе ответа:", e);
        }
        showError(errorText);
        submitButton.disabled = false;
      }
    });

    xhr.addEventListener("error", function () {
      showError("Произошла ошибка сети при загрузке файла.");
      submitButton.disabled = false;
    });

    // Получаем URL для загрузки файла из формы
    const uploadUrl = form.getAttribute('action') || window.location.href;
    xhr.open("POST", uploadUrl, true);
    xhr.setRequestHeader("X-CSRFToken", csrftoken);
    xhr.send(formData);
  });

  // Обновление основного прогресс-бара
  function updateProgress(percent) {
    progressValue.style.width = percent + "%";
    progressValue.textContent = percent + "%";
    progressValue.setAttribute("aria-valuenow", percent);
  }

  // Обновление прогресс-бара S3
  function updateS3Progress(percent) {
    s3ProgressBar.style.width = percent + "%";
    s3ProgressValue.textContent = percent + "%";
  }

  // Функция для отображения ошибок
  function showError(message) {
    errorMessage.textContent = message;
    errorMessage.style.display = "block";
    progressBar.style.display = "none";
    s3ProgressContainer.style.display = "none";
    uploadStatus.style.display = "none";

    // Закрываем SSE соединение если оно существует
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
  }

  // Вспомогательные функции для форматирования
  function formatBytes(bytes, decimals = 2) {
    if (bytes === 0) return "0 Bytes";

    const k = 1024;
    const dm = decimals < 0 ? 0 : decimals;
    const sizes = ["Bytes", "KB", "MB", "GB", "TB"];

    const i = Math.floor(Math.log(bytes) / Math.log(k));

    return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + " " + sizes[i];
  }

  function formatTime(seconds) {
    const hrs = Math.floor(seconds / 3600);
    const mins = Math.floor((seconds % 3600) / 60);
    const secs = Math.floor(seconds % 60);

    let timeString = "";

    if (hrs > 0) {
      timeString += hrs + ":" + (mins < 10 ? "0" : "");
    }

    timeString += mins + ":" + (secs < 10 ? "0" : "") + secs;

    return timeString;
  }

  function capitalizeFirstLetter(string) {
    return string.charAt(0).toUpperCase() + string.slice(1);
  }
}); 