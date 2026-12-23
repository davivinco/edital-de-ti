self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(clients.claim()));
self.addEventListener('push', e => { const d = e.data ? e.data.json() : {}; e.waitUntil(self.registration.showNotification(d.titulo || 'Edital de TI', { body: d.texto || '', icon: '/tela/icone.png', data: d.link || '/painel' })); });
self.addEventListener('notificationclick', e => { e.notification.close(); e.waitUntil(clients.openWindow(new URL(e.notification.data, self.location.origin).pathname)); });
