/**
 * Turniket tizimi — Asosiy JavaScript
 */

// CSRF token olish (Django cookie'dan)
function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

const csrftoken = getCookie('csrftoken');

// Xabarlarni avtomatik yopish (4 soniyadan keyin)
document.addEventListener('DOMContentLoaded', function() {
    const alerts = document.querySelectorAll('.alert-dismissible');
    alerts.forEach(function(alert) {
        setTimeout(function() {
            const bsAlert = new bootstrap.Alert(alert);
            bsAlert.close();
        }, 4000);
    });
});

// Sana tanlagichni avtomatik yuborish
document.addEventListener('DOMContentLoaded', function() {
    const autoSubmitDates = document.querySelectorAll('.auto-submit-date');
    autoSubmitDates.forEach(function(input) {
        input.addEventListener('change', function() {
            this.closest('form').submit();
        });
    });
});

// O'chirish tasdiqlash
document.addEventListener('DOMContentLoaded', function() {
    const deleteForms = document.querySelectorAll('.delete-form');
    deleteForms.forEach(function(form) {
        form.addEventListener('submit', function(e) {
            if (!confirm('Haqiqatan ham o\'chirmoqchimisiz?')) {
                e.preventDefault();
            }
        });
    });
});
