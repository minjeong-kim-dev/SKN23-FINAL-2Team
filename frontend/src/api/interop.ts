/*
File : front/api/interop.ts
Author : 김지우
Create : 2026-03-31
Description : C#의 WebView2와 메시지를 주고받는 통신 브릿지 역할

Modification History :
- 2026-03-31 (김지우) : 초기 생성
*/

export const sendToCad = (action: string, payload?: any) => {
    if (window.chrome && window.chrome.webview) {
        const message = JSON.stringify({ action, payload });
        window.chrome.webview.postMessage(message);
    } else {
        console.warn("WebView2 환경이 아닙니다", action, payload);
    }
};

export const listenFromCad = (callback: (data: any) => void) => {
    const handler = (event: MessageEvent) => {
        try {
            const parsed = typeof event.data === 'string' ? JSON.parse(event.data) : event.data;
            callback(parsed);
        } catch (e) {
            console.error("CAD 메시지 파싱 실패", e);
        }
    };

    if (window.chrome && window.chrome.webview) {
        window.chrome.webview.addEventListener('message', handler);
    }

    return () => {
        if (window.chrome && window.chrome.webview) {
            window.chrome.webview.removeEventListener('message', handler);
        }
    };
};