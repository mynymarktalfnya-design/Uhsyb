import React from 'react';
import { Bell, Search, Sparkles } from 'lucide-react';
import { Input } from '../ui/input';
import { Badge } from '../ui/badge';
import { useAuth } from '../../context/AuthContext';
import { STORE } from '../../config/store';

const Header = ({ title = 'ميني ماركت الفنية' }) => {
  const { user } = useAuth();
  return (
    <header className="premium-header h-[76px] px-6 flex items-center justify-between" dir="rtl">
      <div className="flex items-center gap-4 flex-1">
        <div className="hidden sm:flex w-10 h-10 rounded-xl items-center justify-center bg-amber-50 text-amber-600">
          <Sparkles className="h-5 w-5" />
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">{STORE.name}</p>
          <h1 className="text-xl md:text-2xl font-extrabold text-slate-900 tracking-tight">{title}</h1>
        </div>
      </div>

      <div className="flex items-center gap-3">
        {/* Search */}
        <div className="relative hidden md:block">
          <Search className="absolute right-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
          <Input
            type="search"
            placeholder="بحث..."
            className="w-56 pr-10 text-right bg-slate-50/80 border-transparent focus:bg-white"
            dir="rtl"
          />
        </div>

        {/* Notifications */}
        <button className="relative p-2.5 text-slate-500 hover:text-slate-900 hover:bg-amber-50 rounded-xl transition-colors" aria-label="الإشعارات">
          <Bell className="h-6 w-6" />
          <Badge className="absolute -top-1 -right-1 h-5 w-5 flex items-center justify-center p-0 text-xs bg-red-600">
            3
          </Badge>
        </button>

        {/* Account */}
        <div className="hidden sm:block text-right mr-1">
          <p className="text-sm font-bold text-slate-900">{user?.full_name || 'الحساب'}</p>
          <p className="text-[11px] text-slate-400">مساحة العمل</p>
        </div>
        <div className="hidden sm:flex w-10 h-10 rounded-xl items-center justify-center bg-slate-900 text-amber-300 font-bold shadow-sm">
          {(user?.full_name || 'U').charAt(0)}
        </div>
      </div>
    </header>
  );
};

export default Header;
