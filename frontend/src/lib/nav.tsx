import {
  Award,
  BarChart3,
  Bell,
  BookOpen,
  CalendarClock,
  ClipboardCheck,
  ClipboardList,
  Code2,
  FileCheck2,
  FileSearch,
  Gauge,
  GraduationCap,
  Layers,
  LayoutDashboard,
  Library,
  MailCheck,
  Megaphone,
  MessageSquare,
  Scale,
  ScrollText,
  Settings,
  ShieldCheck,
  Target,
  TrendingUp,
  UserCog,
  Users,
} from "lucide-react";
import type { Role } from "./auth";

export type NavItem = { label: string; to: string; icon: any; end?: boolean };
export type NavSection = { title?: string; items: NavItem[] };

export const NAV: Record<Role, NavSection[]> = {
  student: [
    {
      items: [
        { label: "Dashboard", to: "/student", icon: LayoutDashboard, end: true },
        { label: "Learning Path", to: "/student/learning", icon: BookOpen },
        { label: "Assessments", to: "/student/assessments", icon: ClipboardCheck },
        { label: "My Bookings", to: "/student/bookings", icon: CalendarClock },
        { label: "Elite Tasks", to: "/student/tasks", icon: Target },
        { label: "Practice", to: "/student/practice", icon: Code2 },
      ],
    },
    {
      title: "My progress",
      items: [
        { label: "My Domain", to: "/student/domains", icon: Layers },
        { label: "My Results", to: "/student/results", icon: FileCheck2 },
        { label: "Insights", to: "/student/insights", icon: BarChart3 },
        { label: "Points & Rewards", to: "/student/points", icon: Award },
        { label: "Leaderboard", to: "/student/leaderboard", icon: TrendingUp },
      ],
    },
    {
      title: "Support",
      items: [
        { label: "My Appeals", to: "/student/appeals", icon: Scale },
        { label: "Requests", to: "/requests", icon: MessageSquare },
        { label: "Notifications", to: "/notifications", icon: Bell },
        { label: "Profile", to: "/profile", icon: UserCog },
        { label: "Settings", to: "/student/settings", icon: Settings },
      ],
    },
  ],
  coordinator: [
    {
      items: [
        { label: "Assessment Dashboard", to: "/assessment", icon: LayoutDashboard, end: true },
        { label: "Learning Days", to: "/coordinator/content", icon: Library },
        { label: "Question Banks", to: "/coordinator/question-banks", icon: Code2 },
        { label: "Assessments", to: "/coordinator/assessments", icon: ClipboardCheck },
        { label: "Grading Queue", to: "/faculty/grading", icon: ShieldCheck },
        { label: "Submissions", to: "/coordinator/submissions", icon: ClipboardList },
        { label: "Exam Slots", to: "/coordinator/slots", icon: CalendarClock },
        { label: "Task Evidence", to: "/faculty/evidence", icon: FileSearch },
        { label: "Authorizations", to: "/faculty/authorizations", icon: Target },
      ],
    },
    {
      title: "Insights",
      items: [
        { label: "Students", to: "/coordinator/students", icon: Users },
        { label: "Analytics", to: "/coordinator/analytics", icon: BarChart3 },
      ],
    },
    {
      title: "Support",
      items: [
        { label: "Requests", to: "/requests", icon: MessageSquare },
        { label: "Notifications", to: "/notifications", icon: Bell },
        { label: "Profile", to: "/profile", icon: UserCog },
      ],
    },
  ],
  faculty: [
    {
      items: [
        { label: "Assessment Dashboard", to: "/assessment", icon: LayoutDashboard, end: true },
        { label: "Grading Queue", to: "/faculty/grading", icon: ClipboardCheck },
        { label: "Submissions", to: "/coordinator/submissions", icon: ClipboardList },
        { label: "Task Evidence", to: "/faculty/evidence", icon: FileSearch },
        { label: "Appeals", to: "/faculty/appeals", icon: Scale },
        { label: "Point Adjustments", to: "/faculty/adjustments", icon: Gauge },
        { label: "Authorizations", to: "/faculty/authorizations", icon: ShieldCheck },
      ],
    },
    {
      title: "Insights",
      items: [
        { label: "Students", to: "/coordinator/students", icon: Users },
        { label: "Analytics", to: "/faculty/analytics", icon: BarChart3 },
      ],
    },
    {
      title: "Support",
      items: [
        { label: "Requests", to: "/requests", icon: MessageSquare },
        { label: "Notifications", to: "/notifications", icon: Bell },
        { label: "Profile", to: "/profile", icon: UserCog },
      ],
    },
  ],
  admin: [
    {
      items: [
        { label: "Dashboard", to: "/admin", icon: LayoutDashboard, end: true },
        { label: "Students", to: "/admin/students", icon: GraduationCap },
        { label: "Student Email Authorization", to: "/admin/student-authorizations", icon: MailCheck },
        { label: "Users", to: "/admin/users", icon: Users },
        { label: "Domains", to: "/admin/domains", icon: Layers },
        { label: "Content", to: "/admin/content", icon: Library },
        { label: "Question Banks", to: "/coordinator/question-banks", icon: Code2 },
        { label: "Assessments", to: "/admin/assessments", icon: ClipboardCheck },
        { label: "Elite Tasks", to: "/admin/tasks", icon: Target },
      ],
    },
    {
      title: "Operations",
      items: [
        { label: "Announcements", to: "/admin/announcements", icon: Megaphone },
        { label: "Settings", to: "/admin/settings", icon: Settings },
        { label: "Audit Logs", to: "/admin/audit", icon: ScrollText },
      ],
    },
    {
      title: "Support",
      items: [
        { label: "Notifications", to: "/notifications", icon: Bell },
        { label: "Profile", to: "/profile", icon: UserCog },
      ],
    },
  ],
};

export const ROLE_META: Record<Role, { label: string; icon: any; color: string; blurb: string }> = {
  student: {
    label: "Student",
    icon: GraduationCap,
    color: "#5045E6",
    blurb: "Access your learning path, assessments, daily tasks and rewards.",
  },
  coordinator: {
    label: "Domain Coordinator",
    icon: Library,
    color: "#0ea5e9",
    blurb: "Build learning content, manage assessments and grade submissions.",
  },
  faculty: {
    label: "Faculty Coordinator",
    icon: ShieldCheck,
    color: "#7c3aed",
    blurb: "Review evidence, resolve appeals and supervise point adjustments.",
  },
  admin: {
    label: "Admin",
    icon: UserCog,
    color: "#0f766e",
    blurb: "Govern users, domains, content, platform settings and audit trails.",
  },
};
