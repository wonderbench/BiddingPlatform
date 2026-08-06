import { useSyncExternalStore } from 'react';
import { getAvatarUrl, setAvatarUrl, subscribeAvatar } from '../data/userProfile';

export function useUserAvatar() {
  const avatarUrl = useSyncExternalStore(subscribeAvatar, getAvatarUrl, getAvatarUrl);

  const updateAvatarFromFile = (file: File) =>
    new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const url = String(reader.result || '');
        if (!url) {
          reject(new Error('读取失败'));
          return;
        }
        setAvatarUrl(url);
        resolve(url);
      };
      reader.onerror = () => reject(reader.error ?? new Error('读取失败'));
      reader.readAsDataURL(file);
    });

  const resetAvatar = () => setAvatarUrl(null);

  return { avatarUrl, updateAvatarFromFile, resetAvatar };
}
