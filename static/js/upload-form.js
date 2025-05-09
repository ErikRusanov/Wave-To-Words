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

  let eventSources = {};
  let hasSSEFailed = false; // Флаг для отслеживания неудачного подключения SSE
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

  // Функция для подключения к SSE и получения обновлений о прогрессе
  function initEventSource(uploadId) {
    console.log(`Создание соединения EventSource для uploadId: ${uploadId}`);
    
    // Закрываем предыдущее соединение, если оно существует
    if (eventSources[uploadId]) {
        console.log(`Закрытие предыдущего EventSource для uploadId: ${uploadId}`);
        eventSources[uploadId].close();
    }
    
    // Создаем новое соединение с правильным URL
    const source = new EventSource(`/transcripts/upload-progress/${uploadId}/`);
    eventSources[uploadId] = source;
    
    // Обработка получения данных
    source.onmessage = function(event) {
        try {
            const data = JSON.parse(event.data);
            console.log(`SSE данные для ${uploadId}:`, data);
            
            // Обновляем информацию о файле из полученных данных
            if (!fileData) {
                console.warn("fileData не инициализирован");
                return;
            }
            
            // Обновляем прогресс
            if (data.progress !== undefined) {
                updateProgress(data.progress);
            }
            
            // Обновляем статус
            if (data.status) {
                fileData.status = data.status;
                console.log(`Обновлен статус файла на: ${fileData.status}`);
            }
            
            // Обновляем сообщение
            if (data.message) {
                uploadStatusText.textContent = data.message;
            }
            
            // Обновляем информацию о файле
            updateFileInfo(fileData);
            
            // Если загрузка файла завершена или уже ожидает транскрипции
            if (data.progress >= 100 || data.status === "waiting_for_transcription" || 
                data.status === "completed" || data.status === "error") {
                console.log(`Загрузка завершена, статус: ${data.status}`);
                
                // Показываем блок с деталями файла
                transcriptDetails.style.display = "block";
                
                // Скрываем индикатор загрузки через 1 секунду
                setTimeout(function () {
                    progressBar.style.display = "none";
                    uploadStatus.style.display = "none";
                    
                    // Разблокируем кнопку отправки
                    submitButton.disabled = false;
                    isUploading = false;
                    
                    // Если файл успешно загружен и ожидает транскрипции, перенаправляем на детальную страницу
                    if (data.status === "waiting_for_transcription" && fileData && fileData.id) {
                        // Закрываем соединение перед переходом
                        source.close();
                        delete eventSources[uploadId];
                        
                        // Переход на детальную страницу
                        if (fileData.redirectUrl) {
                            window.location.href = fileData.redirectUrl;
                        } else {
                            window.location.href = `/transcripts/${fileData.id}/`;
                        }
                    }
                }, 1000);
                
                // Закрываем соединение, если обработка полностью завершена или произошла ошибка
                if (data.status === "completed" || data.status === "error") {
                    source.close();
                    delete eventSources[uploadId];
                }
            }
        } catch (error) {
            console.error(`Ошибка обработки SSE события для ${uploadId}:`, error);
        }
    };
    
    // Обработка ошибок
    source.onerror = function(error) {
        console.error(`Ошибка EventSource для ${uploadId}:`, error);
        source.close();
        delete eventSources[uploadId];
    };
    
    return source;
  }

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

        // Подключаемся к SSE для получения обновлений о прогрессе
        if (response.upload_id) {
          console.log(`Получен ID загрузки от сервера: ${response.upload_id}`);

          // Если SSE ранее не подключился или соединение прервалось
          if (!eventSources[response.upload_id] || eventSources[response.upload_id].readyState === 2) {
            initEventSource(response.upload_id);
          }
        } else {
          console.error("Сервер не вернул upload_id");
          isUploading = false;
          submitButton.disabled = false;
        }

        // НЕ показываем блок с деталями сразу, а только когда загрузка полностью завершена
        // Данные будут обновлены через SSE
        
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

          // Подключаемся к SSE для получения обновлений об ошибке (если есть upload_id)
          if (response.upload_id && !eventSources[response.upload_id]) {
            initEventSource(response.upload_id);
          }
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

    // Закрываем SSE соединение если оно существует
    for (let source in eventSources) {
      eventSources[source].close();
    }
    eventSources = {};
    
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
}); 