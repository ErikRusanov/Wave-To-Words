document.addEventListener("DOMContentLoaded", function () {
  const form = document.getElementById("uploadForm");
  if (!form) return; // Выходим, если формы нет на странице
  
  const progressBar = document.querySelector(".progress");
  const progressValue = document.querySelector(".progress-bar");
  const uploadStatus = document.querySelector(".upload-status");
  const uploadStatusText = document.getElementById("uploadStatusText");
  const transcriptDetails = document.getElementById("transcriptDetails");
  const errorMessage = document.getElementById("errorMessage");
  const submitButton = form.querySelector('button[type="submit"]');

  // Скрываем все элементы прогресса при загрузке страницы
  progressBar.style.display = "none";
  uploadStatus.style.display = "none";
  transcriptDetails.style.display = "none";

  // Убрали переменные для SSE - больше не используются
  let isUploading = false; // Флаг для отслеживания состояния загрузки
  let fileData = null; // Сохраняем данные о файле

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

  // Убрали функцию initEventSource - больше не используется для избежания постоянных обновлений

  // Функция для обновления информации о файле
  function updateFileInfo(fileData) {
    console.log(`Обновление информации о файле, статус: ${fileData.status}`);
    
    // Обновляем информацию в блоке деталей
    document.getElementById("fileName").textContent = fileData.name || "";
    document.getElementById("fileSize").textContent = formatBytes(fileData.file_size_bytes || 0);
    document.getElementById("duration").textContent = formatTime(fileData.audio_duration_seconds || 0);
    
    // Формируем статус для отображения
    let statusDisplay = 'Неизвестно';
    switch (fileData.status) {
        case 'queued':
            statusDisplay = 'В очереди';
            break;
        case 'processing':
            statusDisplay = 'Обработка';
            break;
        case 'completed':
            statusDisplay = 'Завершено';
            break;
        case 'waiting_for_transcription':
            statusDisplay = 'Не запущено';
            break;
        case 'error':
            statusDisplay = 'Ошибка';
            break;
        default:
            statusDisplay = fileData.status || 'Неизвестно';
    }
    
    // Устанавливаем статус с соответствующим классом
    const statusElement = document.getElementById("status");
    statusElement.textContent = statusDisplay;
    
    // Очищаем предыдущие классы статуса
    statusElement.className = '';
    statusElement.classList.add('file-status', `file-status-${fileData.status}`);
  }

  // Функция для создания уникального ID загрузки
  function generateUploadId() {
    return "upload_" + Math.random().toString(36).substr(2, 9) + "_" + Date.now();
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    
    // Проверяем, не происходит ли уже загрузка
    if (isUploading) {
      console.log("Загрузка уже выполняется, игнорируем новый запрос");
      return;
    }

    // Скрываем сообщения об ошибках при новой попытке
    errorMessage.style.display = "none";
    // Скрываем блок с информацией о файле при новой загрузке
    transcriptDetails.style.display = "none";

    const formData = new FormData(form);
    const fileInput = document.getElementById("file");

    if (!fileInput.files.length) {
      showError("Пожалуйста, выберите файл для загрузки.");
      return;
    }

    // Собираем начальную информацию о файле
    const selectedFile = fileInput.files[0];
    fileData = {
      name: selectedFile.name,
      file_size_bytes: selectedFile.size,
      audio_duration_seconds: 0, // Длительность узнаем только после обработки сервером
      status: "pending"
    };

    // Проверка на допустимый размер файла (если нужны ограничения)
    if (selectedFile.size > 2 * 1024 * 1024 * 1024) {
      // 2GB
      showError("Файл слишком большой. Максимальный размер 2GB.");
      return;
    }

    // Отмечаем начало процесса загрузки
    isUploading = true;
    
    // Деактивируем кнопку отправки
    submitButton.disabled = true;

    // Показываем прогресс-бар и статус
    progressBar.style.display = "flex";
    uploadStatus.style.display = "flex";
    uploadStatusText.textContent = "Обработка файла...";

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
      }
    });

    xhr.addEventListener("load", function () {
      if (xhr.status === 200) {
        const response = JSON.parse(xhr.responseText);
        
        // Обновляем информацию о файле из ответа сервера
        fileData = {
          id: response.id,
          name: response.name,
          file_size_bytes: response.file_size_bytes,
          audio_duration_seconds: response.audio_duration_seconds,
          status: response.status,
          s3_key: response.s3_key,
          uploadId: response.upload_id,
          redirectUrl: response.redirect_url
        };
        
        console.log("Получен статус от сервера:", fileData.status);

        // Показываем детали файла сразу после получения ответа
        transcriptDetails.style.display = "block";
        updateFileInfo(fileData);
        
        // Скрываем индикатор загрузки
        setTimeout(function () {
          progressBar.style.display = "none";
          uploadStatus.style.display = "none";
          
          // Разблокируем кнопку отправки
          submitButton.disabled = false;
          isUploading = false;
          
          // Если файл в статусе "uploading", начинаем проверку статуса
          if (fileData.status === "uploading") {
            pollUploadStatus(fileData.id);
          } else if (fileData.status === "waiting_for_transcription") {
            // Если файл уже обработан, перенаправляем на детальную страницу
            if (response.redirect_url) {
              window.location.href = response.redirect_url;
            } else {
              window.location.href = `/transcripts/${fileData.id}/`;
            }
          }
        }, 1000);

        // Сбрасываем только форму
        form.reset();
      } else {
        // Ошибка
        let errorText = "Произошла ошибка при загрузке файла.";
        try {
          const response = JSON.parse(xhr.responseText);
          if (response.error) {
            errorText = response.error;
          }

          // Убрали подключение к SSE - больше не используется
        } catch (e) {
          console.error("Ошибка при разборе ответа:", e);
        }
        showError(errorText);
        submitButton.disabled = false;
        isUploading = false;
      }
    });

    xhr.addEventListener("error", function () {
      showError("Произошла ошибка сети при загрузке файла.");
      submitButton.disabled = false;
      isUploading = false;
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
    
    // Обновляем также процентное значение в элементе с классом progress-percentage, если он существует
    const progressPercentage = document.querySelector(".progress-percentage");
    if (progressPercentage) {
      progressPercentage.textContent = percent + "%";
    }
    
    // Обновляем надпись этапа загрузки в зависимости от прогресса
    const progressLabel = document.querySelector(".progress-label");
    if (progressLabel) {
      if (percent < 50) {
        progressLabel.textContent = "Загрузка файла";
      } else if (percent >= 50 && percent < 80) {
        progressLabel.textContent = "Подготовка аудио";
      } else {
        progressLabel.textContent = "Загрузка в хранилище";
      }
    }
  }

  // Функция для отображения ошибок
  function showError(message) {
    errorMessage.textContent = message;
    errorMessage.style.display = "block";
    progressBar.style.display = "none";
    uploadStatus.style.display = "none";
    transcriptDetails.style.display = "none";

    // Убрали закрытие SSE соединений - больше не используются
    
    // Сбрасываем флаг загрузки
    isUploading = false;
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
    if (!seconds || seconds === 0) return "0:00";
    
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
    if (!string) return "";
    return string.charAt(0).toUpperCase() + string.slice(1);
  }

  // Функция для проверки статуса обработки файла
  function checkUploadStatus(transcriptId) {
    return fetch(`/transcripts/${transcriptId}/status/`, {
      method: 'GET',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
      }
    })
    .then(response => {
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }
      return response.json();
    });
  }

  // Функция для периодической проверки статуса
  function pollUploadStatus(transcriptId, maxAttempts = 60) {
    let attempts = 0;
    
    const poll = () => {
      attempts++;
      
      checkUploadStatus(transcriptId)
        .then(data => {
          console.log('Статус обработки:', data.status);
          
          if (data.status === 'waiting_for_transcription') {
            // Обработка завершена, перенаправляем на страницу транскрипта
            window.location.href = `/transcripts/${transcriptId}/`;
          } else if (data.status === 'error') {
            // Произошла ошибка
            showError('Ошибка при обработке файла. Попробуйте еще раз.');
            submitButton.disabled = false;
            isUploading = false;
          } else if (attempts < maxAttempts) {
            // Продолжаем проверку
            setTimeout(poll, 2000); // Проверяем каждые 2 секунды
          } else {
            // Превышено максимальное количество попыток
            showError('Превышено время ожидания обработки файла.');
            submitButton.disabled = false;
            isUploading = false;
          }
        })
        .catch(error => {
          console.error('Ошибка при проверке статуса:', error);
          if (attempts < maxAttempts) {
            setTimeout(poll, 2000);
          } else {
            showError('Ошибка при проверке статуса обработки.');
            submitButton.disabled = false;
            isUploading = false;
          }
        });
    };
    
    // Начинаем проверку через 1 секунду
    setTimeout(poll, 1000);
  }
}); 