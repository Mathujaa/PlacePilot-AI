import { createContext, useCallback, useContext, useState } from "react";

const CoordinatorContext = createContext(null);

export function CoordinatorProvider({ children }) {
  // Stored strictly in memory for runtime demo use — never in localStorage
  const [coordinatorToken, setCoordinatorToken] = useState("");
  const [toasts, setToasts] = useState([]);

  const addToast = useCallback((message, type = "info") => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  return (
    <CoordinatorContext.Provider
      value={{
        coordinatorToken,
        setCoordinatorToken,
        toasts,
        addToast,
        dismissToast,
      }}
    >
      {children}
    </CoordinatorContext.Provider>
  );
}

export function useCoordinator() {
  const ctx = useContext(CoordinatorContext);
  if (!ctx) {
    throw new Error("useCoordinator must be used within CoordinatorProvider");
  }
  return ctx;
}
